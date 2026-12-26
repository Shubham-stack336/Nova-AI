"""Automated test suite covering multi-user isolation, pairing, plugins, and core actions."""
from pathlib import Path
import sys
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import cloud_server
import server
from nova.actions import ALLOWED_ACTIONS, execute_action
from nova.auth import claim_pairing_code, create_pairing_code, register_user, verify_device_token
from nova.brain import NovaBrain
from nova.memory import add_note, get_all_facts, list_notes, save_fact
from nova.plugins import get_tool_schemas


def test_multi_user_isolation():
    u1 = f"u1_{uuid.uuid4().hex[:6]}"
    u2 = f"u2_{uuid.uuid4().hex[:6]}"
    add_note("Secret note for user 1", user_id=u1)
    add_note("Secret note for user 2", user_id=u2)
    save_fact("city", "Delhi", user_id=u1)
    save_fact("city", "Mumbai", user_id=u2)

    assert list_notes(user_id=u1) == ["Secret note for user 1"]
    assert list_notes(user_id=u2) == ["Secret note for user 2"]
    assert get_all_facts(user_id=u1)["city"] == "Delhi"
    assert get_all_facts(user_id=u2)["city"] == "Mumbai"


def test_auth_and_device_pairing():
    uname = f"tester_{uuid.uuid4().hex[:6]}"
    ok, reg = register_user(uname, "secret123")
    assert ok is True
    uid = reg["user_id"]

    pair = create_pairing_code(uid)
    assert len(pair["code"]) == 6

    claimed_ok, dev = claim_pairing_code(pair["code"], "TestLaptop", "Windows 11")
    assert claimed_ok is True
    verified = verify_device_token(dev["device_id"], dev["device_token"])
    assert verified is not None and verified["user_id"] == uid


def test_cloud_server_auth_and_memory():
    client = TestClient(cloud_server.app)
    assert client.get("/api/status").status_code == 401

    uname = f"cloud_{uuid.uuid4().hex[:6]}"
    r_reg = client.post("/api/auth/register", json={"username": uname, "password": "password123"})
    assert r_reg.status_code == 200
    token = r_reg.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    r_status = client.get("/api/status", headers=headers)
    assert r_status.status_code == 200
    assert r_status.json()["username"] == uname

    r_fact = client.post("/api/memory/fact", json={"key": "lang", "value": "Hinglish"}, headers=headers)
    assert r_fact.status_code == 200
    assert r_fact.json()["facts"]["lang"] == "Hinglish"

    r_wf = client.post("/api/workflows", json={"name": "test_routine", "apps": "vscode, chrome"}, headers=headers)
    assert r_wf.status_code == 200
    assert "test_routine" in r_wf.json()["workflows"]

    r_doc = client.post(
        "/api/docs/summarize",
        headers=headers,
        files={"file": ("sample.txt", b"Nova AI supports multi-user cloud and local companion mode.", "text/plain")},
        data={"question": "What does Nova AI support?"},
    )
    assert r_doc.status_code == 200 and bool(r_doc.json().get("reply"))


def test_brain_no_arabic_model_and_offline_fallback():
    b = NovaBrain(user_id="test_brain")
    assert "allam" not in b.model.lower()
    assert all("allam" not in m.lower() for m in b.fallback_models)

    off_time = b._offline_fallback("what time is it")
    assert off_time is not None and off_time["actions"][0]["action"] == "get_time_date"

    off_app = b._offline_fallback("open chrome")
    assert off_app is not None and off_app["actions"][0]["params"]["app"] == "chrome"


def test_plugins_and_core_actions():
    schemas = get_tool_schemas()
    names = {s["function"]["name"] for s in schemas}
    for required in ("find_file", "open_file", "web_search", "query_docs", "run_workflow", "morning_briefing"):
        assert required in names
        assert required in ALLOWED_ACTIONS

    res = execute_action("find_file", {"query": "prime"})
    assert "prime" in res.lower()


def test_local_server_stop_endpoint():
    client = TestClient(server.app)
    r = client.post("/api/stop")
    assert r.status_code == 200 and r.json()["ok"] is True


if __name__ == "__main__":
    test_multi_user_isolation()
    test_auth_and_device_pairing()
    test_cloud_server_auth_and_memory()
    test_brain_no_arabic_model_and_offline_fallback()
    test_plugins_and_core_actions()
    test_local_server_stop_endpoint()
    print("ALL PHASE 1-5 TESTS PASSED")
