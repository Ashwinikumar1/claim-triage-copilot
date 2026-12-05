# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""Renders docs/architecture/gcp_architecture.png with official GCP icons.

    python docs/architecture/gcp_architecture.py
"""

from pathlib import Path

from diagrams import Cluster, Diagram, Edge
from diagrams.gcp.compute import CloudRun
from diagrams.gcp.database import Firestore
from diagrams.gcp.devtools import GCR, Build
from diagrams.gcp.ml import AIPlatform, VertexAI
from diagrams.gcp.operations import Logging
from diagrams.gcp.security import IAP, SecretManager
from diagrams.gcp.storage import GCS
from diagrams.onprem.client import User, Users

OUT = Path(__file__).resolve().parent / "gcp_architecture"

graph_attr = {
    "bgcolor": "white",
    "pad": "0.6",
    "nodesep": "0.7",
    "ranksep": "1.6",
    "fontsize": "22",
    "fontname": "Helvetica",
    "splines": "spline",
}
node_attr = {"fontsize": "13", "fontname": "Helvetica"}
cluster_attr = {"fontsize": "15", "fontname": "Helvetica Bold", "margin": "22"}

with Diagram(
    "Larkspur claims desk on Google Cloud",
    filename=str(OUT),
    direction="LR",
    outformat="png",
    show=False,
    graph_attr=graph_attr,
    node_attr=node_attr,
):
    claimant = User("Claimant\n(chat + photos)")
    adjusters = Users("Adjusters")

    with Cluster("Google Cloud Project", graph_attr={**cluster_attr, "bgcolor": "#F3F6FC"}):
        with Cluster("Agent runtime", graph_attr={**cluster_attr, "bgcolor": "#E8F0FE"}):
            engine = AIPlatform("Vertex AI Agent Engine\nADK agent graph\n(router + 6 agents)")
            run = CloudRun("Cloud Run\nADK API server\n+ adjuster dashboard")

        iap = IAP("Identity-Aware\nProxy")
        gemini = VertexAI("Gemini 2.5 Flash\nchat + vision")

        with Cluster("Data", graph_attr={**cluster_attr, "bgcolor": "#E6F4EA"}):
            store = Firestore("Firestore\nclaim records")
            bucket = GCS("Cloud Storage\nstaging + photos")

        secrets = SecretManager("Secret Manager\ndashboard token")
        logs = Logging("Cloud Logging\n+ Trace")

        with Cluster("CI / CD", graph_attr={**cluster_attr, "bgcolor": "#FEF7E0"}):
            build = Build("Cloud Build\nruff + pytest")
            registry = GCR("Artifact Registry")

    # Rank 0: people and the build pipeline. Rank 1: entry points and secrets.
    # Rank 2: agent runtime. Rank 3: model, data and logs.
    claimant >> Edge(label="chat + photos", color="#1A73E8", penwidth="2", minlen="2") >> engine
    adjusters >> Edge(color="#1A73E8", penwidth="2") >> iap
    iap >> Edge(label="authenticated", color="#1A73E8", penwidth="2") >> run
    claimant >> Edge(style="invis") >> secrets
    secrets >> Edge(style="dashed", color="#EA4335", label="secret refs") >> engine
    secrets >> Edge(style="dashed", color="#EA4335") >> run
    build >> Edge(color="#F9AB00") >> registry
    registry >> Edge(label="image", color="#F9AB00") >> run
    engine >> Edge(label="reasoning + vision", color="#34A853", penwidth="2") >> gemini
    run >> Edge(color="#34A853") >> gemini
    engine >> Edge(label="hand-off", color="#5F6368") >> store
    run >> Edge(label="read / decide", color="#5F6368") >> store
    engine >> Edge(style="dashed", color="#5F6368") >> bucket
    engine >> Edge(style="dotted", color="#9AA0A6") >> logs
    run >> Edge(style="dotted", color="#9AA0A6") >> logs
