# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Minimal Google Cloud architecture diagram renderer (Graphviz + official GCP icons).

Produces "card" style diagrams: themed region/cluster boxes, icon cards with a title and
a short description, colour-coded edges and a legend.

    d = Arch("Title", "subtitle")
    with d.group("gcp", "Google Cloud Project", "outer"):
        with d.group("run", "Cloud Run", "blue"):
            d.card("api", "run", "API", "FastAPI · ADK")
    d.edge("user", "api", "HTTPS", kind="deploy")
    d.render("docs/architecture/gcp_architecture")  # -> .png
"""
from __future__ import annotations

import contextlib
import html
import os
import shutil
import subprocess
import tempfile

try:  # icons ship with the `diagrams` package (pip install diagrams)
    import diagrams as _diagrams
    _ICON_ROOT = os.path.join(os.path.dirname(os.path.dirname(_diagrams.__file__)), "resources")
except Exception:  # pragma: no cover
    _ICON_ROOT = os.path.join(os.path.dirname(__file__), "icons")

ICONS = {
    # compute / serverless
    "run": "gcp/compute/run.png", "functions": "gcp/compute/functions.png", "gke": "gcp/compute/kubernetes-engine.png",
    "gce": "gcp/compute/compute-engine.png",
    # AI
    "vertex": "gcp/ml/vertex-ai.png", "gemini": "gcp/ml/vertex-ai.png", "stt": "gcp/ml/speech-to-text.png",
    "tts": "gcp/ml/text-to-speech.png", "translate": "gcp/ml/translation-api.png", "vision": "gcp/ml/vision-api.png",
    "aihub": "gcp/ml/ai-hub.png", "nlp": "gcp/ml/natural-language-api.png",
    # data
    "bigquery": "gcp/analytics/bigquery.png", "pubsub": "gcp/analytics/pubsub.png", "gcs": "gcp/storage/storage.png",
    "firestore": "gcp/database/firestore.png", "sql": "gcp/database/sql.png", "spanner": "gcp/database/spanner.png",
    "memorystore": "gcp/database/memorystore.png", "dataflow": "gcp/analytics/dataflow.png",
    "healthcare": "gcp/analytics/dataproc.png",
    # security / ops
    "secret": "gcp/security/secret-manager.png", "iam": "gcp/security/iam.png", "iap": "gcp/security/iap.png",
    "kms": "gcp/security/key-management-service.png", "armor": "gcp/network/armor.png",
    "lb": "gcp/network/load-balancing.png", "vpc": "gcp/network/virtual-private-cloud.png",
    "apigw": "gcp/api/api-gateway.png", "apigee": "gcp/api/apigee.png", "endpoints": "gcp/api/endpoints.png",
    "logging": "gcp/operations/logging.png", "monitoring": "gcp/operations/monitoring.png",
    "build": "gcp/devtools/build.png", "registry": "gcp/devtools/container-registry.png",
    "scheduler": "gcp/devtools/scheduler.png", "tasks": "gcp/devtools/tasks.png",
    # generic
    "python": "programming/language/python.png", "user": "onprem/client/user.png", "users": "onprem/client/users.png",
    "phone": "generic/device/mobile.png", "browser": "onprem/client/client.png", "server": "generic/compute/rack.png",
    "database": "generic/database/sql.png", "doc": "generic/storage/storage.png", "fastapi": "programming/framework/fastapi.png",
    "react": "programming/framework/react.png", "github": "onprem/vcs/github.png",
}

THEMES = {  # (border, fill, title colour)
    "outer": ("#5F6368", "#FFFFFF", "#202124"),
    "external": ("#5F6368", "#F8F9FA", "#202124"),
    "blue": ("#4285F4", "#EEF4FE", "#1A56B8"),
    "region": ("#4285F4", "#F6F9FE", "#1A56B8"),
    "green": ("#34A853", "#EDF7EF", "#1E7B34"),
    "red": ("#EA4335", "#FDEEEC", "#B3261E"),
    "orange": ("#F29900", "#FEF5E6", "#B06000"),
    "teal": ("#12A4AF", "#E8F6F7", "#0B6E75"),
    "purple": ("#9334E6", "#F5EDFD", "#6A1FB0"),
    "yellow": ("#F9AB00", "#FEF7E0", "#9A6700"),
    "gray": ("#80868B", "#F1F3F4", "#3C4043"),
}

EDGES = {  # kind -> (colour, style, penwidth, legend text)
    "deploy": ("#4285F4", "solid", "1.6", "Request / data flow"),
    "gemini": ("#34A853", "bold", "2.2", "Gemini / Vertex AI calls"),
    "proposed": ("#EA4335", "dashed", "1.4", "Proposed / optional"),
    "telemetry": ("#9334E6", "dotted", "1.4", "Secrets & telemetry"),
    "async": ("#F29900", "dashed", "1.4", "Async / batch"),
}


def _icon(key: str) -> str:
    path = os.path.join(_ICON_ROOT, ICONS.get(key, key))
    return path if os.path.exists(path) else os.path.join(_ICON_ROOT, ICONS["server"])


class Arch:
    def __init__(self, title: str, subtitle: str = "", legend: tuple[str, ...] | None = None):
        self.title, self.subtitle = title, subtitle
        self.lines: list[str] = []
        self.edges: list[str] = []
        self.used_kinds: list[str] = []
        self.legend = legend
        self._depth = 0

    # -- building blocks -------------------------------------------------
    @contextlib.contextmanager
    def group(self, gid: str, label: str, theme: str = "blue", dashed: bool = False):
        border, fill, fc = THEMES[theme]
        style = "rounded,filled" + (",dashed" if dashed else "")
        ind = "  " * (self._depth + 1)
        self.lines.append(
            f'{ind}subgraph cluster_{gid} {{ label=<<B>{html.escape(label)}</B>>; labeljust=l; labelloc=t; style="{style}"; '
            f'color="{border}"; fillcolor="{fill}"; fontcolor="{fc}"; fontsize=15; penwidth=1.6; margin=14;')
        self._depth += 1
        try:
            yield
        finally:
            self._depth -= 1
            self.lines.append(f"{ind}}}")

    def card(self, nid: str, icon: str, title: str, subtitle: str = "", border: str = "#DADCE0", dashed: bool = False):
        sub = "".join(f'<BR/><FONT POINT-SIZE="10" COLOR="#5F6368">{html.escape(s)}</FONT>' for s in subtitle.split("\n") if s)
        style = ' STYLE="rounded,dashed"' if dashed else ' STYLE="rounded"'
        label = (
            f'<<TABLE BORDER="1.4" CELLBORDER="0" CELLSPACING="0" CELLPADDING="7" BGCOLOR="white" COLOR="{border}"{style}>'
            f'<TR><TD FIXEDSIZE="TRUE" WIDTH="46" HEIGHT="46"><IMG SRC="{_icon(icon)}" SCALE="TRUE"/></TD></TR>'
            f'<TR><TD WIDTH="150"><B><FONT POINT-SIZE="12" COLOR="#202124">{html.escape(title)}</FONT></B>{sub}</TD></TR></TABLE>>'
        )
        self.lines.append(f'{"  " * (self._depth + 1)}{nid} [shape=plain, label={label}];')

    def stack(self, *ids: str):
        """Place nodes in the same rank (stacked vertically in LR layout)."""
        self.lines.append(f'{"  " * (self._depth + 1)}{{ rank=same; {"; ".join(ids)}; }}')
        for a, b in zip(ids, ids[1:]):
            self.edges.append(f"  {a} -> {b} [style=invis];")

    def edge(self, a: str, b: str, label: str = "", kind: str = "deploy", both: bool = False, constraint: bool = True,
             tailport: str = "", headport: str = ""):
        """kind: deploy|gemini|proposed|telemetry|async. ports: n|s|e|w to pin where the line leaves/enters a card."""
        color, style, pw, _ = EDGES[kind]
        if kind not in self.used_kinds:
            self.used_kinds.append(kind)
        lab = (f', xlabel=<<TABLE BORDER="0" CELLPADDING="2" BGCOLOR="white"><TR><TD><FONT FACE="Helvetica" POINT-SIZE="10" COLOR="{color}">'
               f'<B>{html.escape(label)}</B></FONT></TD></TR></TABLE>>') if label else ""
        extra = (", dir=both" if both else "") + ("" if constraint else ", constraint=false")
        extra += (f", tailport={tailport}" if tailport else "") + (f", headport={headport}" if headport else "")
        self.edges.append(f'  {a} -> {b} [color="{color}", style={style}, penwidth={pw}, arrowsize=0.8{lab}{extra}];')

    # -- output ------------------------------------------------------------
    def _legend(self) -> str:
        kinds = self.legend or tuple(self.used_kinds)
        cells = "".join(
            f'<TD><FONT COLOR="{EDGES[k][0]}" POINT-SIZE="13"><B>{"━━▶" if EDGES[k][1] in ("solid", "bold") else ("╍╍▶" if EDGES[k][1] == "dashed" else "┈┈▶")}</B></FONT></TD>'
            f'<TD ALIGN="LEFT"><FONT POINT-SIZE="11" COLOR="#3C4043">{html.escape(EDGES[k][3])}</FONT></TD><TD WIDTH="24"></TD>'
            for k in kinds)
        return (f'<TABLE BORDER="1" CELLBORDER="0" COLOR="#DADCE0" STYLE="rounded" CELLPADDING="5" '
                f'BGCOLOR="#F8F9FA"><TR>{cells}</TR></TABLE>')

    def dot(self) -> str:
        sub = f'<BR/><FONT POINT-SIZE="12" COLOR="#5F6368">{html.escape(self.subtitle)}</FONT>' if self.subtitle else ""
        head = [
            "digraph G {",
            f'  graph [rankdir=LR, splines=ortho, nodesep=0.6, ranksep=1.1, forcelabels=true, concentrate=false, pad=0.4, bgcolor=white, fontname="Helvetica", '
            f'newrank=true, compound=true, labelloc=t, label=<<B><FONT POINT-SIZE="22" COLOR="#202124">{html.escape(self.title)}</FONT></B>{sub}<BR/> >];',
            f'  subgraph cluster__root {{ penwidth=0; labelloc=b; labeljust=c; label=<{self._legend()}>;',
            '  node [fontname="Helvetica"]; edge [fontname="Helvetica"];',
        ]
        return "\n".join(head + self.lines + ["  }"] + self.edges + ["}"])

    def render(self, path_without_ext: str, dpi: int = 160) -> str:
        if not shutil.which("dot"):
            raise RuntimeError("Graphviz 'dot' is required (brew install graphviz / apt-get install graphviz)")
        out = f"{path_without_ext}.png"
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".dot", delete=False) as f:
            f.write(self.dot())
            src = f.name
        subprocess.run(["dot", "-Tpng", f"-Gdpi={dpi}", src, "-o", out], check=True)
        os.unlink(src)
        return out
