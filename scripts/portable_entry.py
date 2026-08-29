from __future__ import annotations

import argparse
import http.client
import json
import tempfile
import threading
from pathlib import Path
from typing import Any

from tt_agent.doctor import collect_doctor_report, write_doctor_report


def collect_catalog_report() -> dict[str, Any]:
    from tt_agent.template_catalog import TemplateCatalog

    catalog = TemplateCatalog()
    templates = []
    for entry in catalog.list():
        rule_pack = catalog.rule_pack_path(entry.id)
        templates.append(
            {
                "id": entry.id,
                "publication": entry.publication,
                "version": entry.version,
                "coverage": entry.coverage,
                "rule_pack_valid": rule_pack.is_file(),
            }
        )
    return {
        "schema_version": "1.0",
        "passed": bool(templates) and all(item["rule_pack_valid"] for item in templates),
        "template_count": len(templates),
        "templates": templates,
    }


def write_catalog_report(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def collect_capabilities_report(root: Path) -> dict[str, Any]:
    from docx import Document

    from tt_agent.credentials import ALLOWED_CREDENTIALS
    from tt_agent.web_app import FRONTEND_ROOT
    from tt_agent.web_server import create_workspace_server
    from tt_agent.workspace_service import WorkspaceService

    temporary = tempfile.TemporaryDirectory(
        prefix="tt-agent-capabilities-",
        dir=root.resolve(),
    )
    data_root = Path(temporary.name)
    service = WorkspaceService(data_root)
    bootstrap = service.bootstrap()
    tool_names = {item["name"] for item in bootstrap["agent_tools"]}
    required_tools = {
        "knowledge.build_guidance",
        "format.answer_question",
        "format.next_stage",
        "format.review_stage",
        "format.retry_pdf",
        "research.approve_query",
        "research.run_approved_query",
        "research.search_local_evidence",
        "language.apply_review",
    }

    local_chat = service.chat_send("请按期刊模板修改论文格式")
    local_action = local_chat["conversation"]["messages"][-1]["action"]
    local_route_ok = local_action == {"type": "start_task", "kind": "format"}
    local_network_ok = local_chat["conversation"]["network_used"] is False

    knowledge_status = service.knowledge_status()
    knowledge_chat = service.chat_send(
        "导师式分析 观察性研究中的相关能否写成因果结论"
    )
    knowledge_message = knowledge_chat["conversation"]["messages"][-1]
    knowledge_ok = bool(
        knowledge_status.get("status") == "ready"
        and knowledge_status.get("card_count", 0) >= 30
        and knowledge_message.get("action", {}).get("type") == "knowledge_guidance"
        and knowledge_chat["conversation"]["network_used"] is False
    )

    smoke_document = data_root / "stateful-chat-smoke.docx"
    document = Document()
    document.add_paragraph("Local stateful conversation smoke test.")
    document.save(smoke_document)
    smoke_rules = data_root / "stateful-chat-rules.json"
    smoke_rules.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "id": "stateful-chat-smoke",
                "name": "Stateful chat smoke",
                "version": "1.0.0",
                "source": {"type": "smoke", "status": "demo_only"},
            },
            ensure_ascii=True,
            indent=2,
        )
        + "\n",
        encoding="ascii",
    )
    smoke_project = data_root / "stateful-chat-project"
    created = service.create_format_project(
        str(smoke_document),
        str(smoke_project),
        "rules",
        str(smoke_rules),
        export_pdf=False,
    )
    first_question = created["session"]["questions"][0]
    stateful_chat = service.chat_send("允许", str(smoke_project))
    answered_question = stateful_chat["workspace"]["session"]["questions"][0]
    stateful_chat_ok = bool(
        first_question["id"] == "confirm-rule-pack"
        and answered_question["answer"] == "yes"
        and stateful_chat["workspace"]["session"]["state"] == "ready"
        and stateful_chat["conversation"]["network_used"] is False
    )

    research_project = data_root / "research-attachment-project"
    service.create_research_project(
        "portable local RIS smoke",
        str(research_project),
        providers=["crossref"],
    )
    smoke_ris = data_root / "research-attachment-smoke.ris"
    smoke_ris.write_text(
        "TY  - JOUR\n"
        "TI  - Portable local RIS smoke\n"
        "AU  - Local Test\n"
        "PY  - 2026\n"
        "ER  -\n",
        encoding="ascii",
    )
    research_chat = service.chat_send(
        "导入这个 RIS",
        str(research_project),
        attachments=[str(smoke_ris)],
    )
    research_attachment_ok = bool(
        research_chat["workspace"]["session"]["result_count"] == 1
        and research_chat["conversation"]["network_used"] is False
    )

    service.update_settings(
        {
            "default_model_provider": "responses-compatible",
            "default_model": "portable-smoke-model",
            "compatible_endpoint": "http://127.0.0.1:9999/v1/responses",
        }
    )
    planned = service.chat_send("请理解这条没有本地映射的请求")
    planner_action = planned["conversation"]["messages"][-1]["action"]
    planner_requests = planned["conversation"]["planner_requests"]
    planner_preview_ok = bool(
        planner_action
        and planner_action.get("type") == "planner_approval"
        and len(planner_requests) == 1
        and planner_requests[0]["status"] == "pending_approval"
        and planner_requests[0]["input_integrity"] == "verified"
        and planned["conversation"]["network_used"] is False
    )

    dpapi_secret = "tt-agent-portable-dpapi-smoke-secret"
    service.credentials.set("COMPATIBLE_API_KEY", dpapi_secret)
    credential_file = service.credentials.path
    encrypted = credential_file.read_text(encoding="ascii")
    dpapi_ok = (
        service.credentials.get("COMPATIBLE_API_KEY") == dpapi_secret
        and dpapi_secret not in encrypted
    )
    service.credentials.delete("COMPATIBLE_API_KEY")

    server = create_workspace_server(
        service,
        static_root=FRONTEND_ROOT,
        token="portable-capabilities-smoke-token",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    health_ok = False
    index_ok = False
    rpc_ok = False
    try:
        connection = http.client.HTTPConnection(host, port, timeout=5)
        connection.request("GET", "/api/health")
        health = connection.getresponse()
        health_payload = json.loads(health.read().decode("utf-8"))
        health_ok = health.status == 200 and health_payload.get("scope") == "localhost"
        connection.close()

        connection = http.client.HTTPConnection(host, port, timeout=5)
        connection.request("GET", "/")
        index = connection.getresponse()
        index_body = index.read().decode("utf-8")
        index_ok = index.status == 200 and '<div id="root"></div>' in index_body
        connection.close()

        rpc_body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": "portable-smoke",
                "method": "system.bootstrap",
                "params": {},
            }
        )
        connection = http.client.HTTPConnection(host, port, timeout=5)
        connection.request(
            "POST",
            "/api/rpc",
            body=rpc_body.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-TT-Token": "portable-capabilities-smoke-token",
            },
        )
        rpc_response = connection.getresponse()
        rpc_payload = json.loads(rpc_response.read().decode("utf-8"))
        rpc_ok = bool(
            rpc_response.status == 200
            and rpc_payload.get("result", {})
            .get("capabilities", {})
            .get("conversation_model_planner")
        )
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    checks = {
        "conversation_capability": bootstrap["capabilities"].get("conversation") is True,
        "planner_capability": bootstrap["capabilities"].get("conversation_model_planner") is True,
        "tool_manifest": required_tools.issubset(tool_names),
        "academic_knowledge_without_network": knowledge_ok,
        "compatible_credential_allowlisted": "COMPATIBLE_API_KEY" in ALLOWED_CREDENTIALS,
        "local_route_without_network": local_route_ok and local_network_ok,
        "stateful_format_answer_without_network": stateful_chat_ok,
        "local_research_attachment_import_without_network": research_attachment_ok,
        "planner_preview_without_network": planner_preview_ok,
        "windows_dpapi_round_trip": dpapi_ok,
        "localhost_health": health_ok,
        "react_index": index_ok,
        "authenticated_rpc": rpc_ok,
    }
    report = {
        "schema_version": "1.0",
        "passed": all(checks.values()),
        "checks": checks,
        "tool_count": len(tool_names),
        "credential_names": sorted(ALLOWED_CREDENTIALS),
        "frontend_root": str(FRONTEND_ROOT),
    }
    temporary.cleanup()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--doctor-report", type=Path)
    parser.add_argument("--catalog-report", type=Path)
    parser.add_argument("--capabilities-report", type=Path)
    parser.add_argument("--project", type=Path)
    args, _unknown = parser.parse_known_args()
    if args.doctor_report:
        report = collect_doctor_report(args.doctor_report.parent)
        write_doctor_report(report, args.doctor_report)
        return 0 if report["passed"] else 2
    if args.catalog_report:
        report = collect_catalog_report()
        write_catalog_report(report, args.catalog_report)
        return 0 if report["passed"] else 3
    if args.capabilities_report:
        report = collect_capabilities_report(args.capabilities_report.parent)
        write_catalog_report(report, args.capabilities_report)
        return 0 if report["passed"] else 4
    from tt_agent.web_app import main as workspace_main

    return workspace_main(args.project)


if __name__ == "__main__":
    raise SystemExit(main())
