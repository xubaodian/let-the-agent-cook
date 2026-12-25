import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from agent_cook.desktop import dispatch
from agent_cook.settings import AgentConfig


class SetupTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("agent_cook.settings.settings_directory",return_value=self.folder))
        self.keys = {}
        ring = MagicMock()
        ring.get_password.side_effect = lambda s, k: self.keys.get(k)
        ring.set_password.side_effect = lambda s, k, v: self.keys.update({k: v})
        ring.delete_password.side_effect = lambda s, k: self.keys.pop(k)
        self.enterContext(patch("agent_cook.settings._keyring",return_value=ring))
        self.provider = self.enterContext(patch("agent_cook.desktop._openrouter", return_value={}))
        self.setup = dict(action="save", openrouter="fixture-provider", exa="fixture-search",
                          chat="demo/chat", image="demo/img", turns=123)

    def test_login_diagnostics_reach_the_renderer_without_raw_exceptions(self):
        from io import BytesIO
        from types import SimpleNamespace
        from agent_cook.desktop import main
        from agent_cook.model.chatgpt_auth import ChatGPTError
        for error in [ChatGPTError("无法下载验签公钥（KEY_NETWORK）"), ValueError("untrusted_secret")]:
            reply = BytesIO()
            with patch("agent_cook.desktop.dispatch", side_effect=error), \
                 patch("sys.stdin", SimpleNamespace(buffer=BytesIO(b'{"action":"chatgptLogin"}'))), \
                 patch("sys.stdout", SimpleNamespace(buffer=reply)):
                main()
            text = json.loads(reply.getvalue())["error"]
            self.assertNotIn("untrusted_secret", text)
            self.assertEqual("KEY_NETWORK" in text, isinstance(error, ChatGPTError))

    def test_reasoning_options_follow_the_provider_and_preserve_the_existing_catalog(self):
        import httpx
        rows = [
            {"id": "some", "reasoning": {"supported_efforts": ["high", "low", "none", "extra"]}},
            {"id": "all", "reasoning": {"supported_efforts": None}},
            {"id": "omitted", "reasoning": {"mandatory": True}},
            {"id": "none"}, {"id": "invalid", "reasoning": {"supported_efforts": "high"}},
        ]
        for row in rows:
            row["supported_parameters"] = ["tools", "reasoning"]
        with patch("httpx.get", return_value=httpx.Response(200, json={"data": rows})):
            data = dispatch(dict(action="models", kind="chat", includeReasoning=True))
        self.assertEqual(data["supportedEfforts"], {
            "some": ["none", "low", "high"], "all": ["none", "minimal", "low", "medium", "high", "xhigh"],
            "omitted": [], "none": [], "invalid": [],
        })
        self.assertEqual(sorted(data["supportedEfforts"]), data["chats"])

    def test_reasoning_preferences_are_atomic_per_model_and_removed_with_the_model(self):
        self.assertEqual(dispatch(self.setup)["chatEfforts"], {})
        edits = {"chat": {"add": ["other"], "remove": []}}
        efforts = {"demo/chat": "high", "other": "xhigh"}
        dispatch({**self.setup, "modelChanges": edits, "effortChanges": efforts})
        self.assertEqual(dispatch({"action": "status"})["chatEfforts"], efforts)
        for invalid in ([], {"demo/chat": "ultra"}, {"nonexistent": "high"}):
            with self.assertRaises(ValueError):
                dispatch({**self.setup, "effortChanges": invalid})
            self.assertEqual(AgentConfig.load().models.chat_efforts, efforts)
        cleared = dispatch({**self.setup, "effortChanges": {"demo/chat": "default"}})
        self.assertEqual(cleared["chatEfforts"], {"other": "xhigh"})
        dispatch({**self.setup, "modelChanges": {"chat": {"add": [], "remove": ["other"]}}})
        self.assertNotIn("chat_efforts", json.loads(AgentConfig.load().path.read_text())["models"])

    def test_new_install_reopens_without_revealing_key(self):
        self.assertFalse(dispatch({"action":"status"})["sources"]["openrouter"])
        data = dispatch(self.setup)
        config = AgentConfig.load()
        self.assertEqual(config.api_key("openrouter"), "fixture-provider")
        self.assertEqual(config.api_key("exa"), "fixture-search")
        self.assertNotIn("fixture-", json.dumps(data)+config.path.read_text())
        self.assertEqual(dispatch({"action":"status"})["chat"], "demo/chat")
        self.assertEqual(config.run["max_turns"],123)
        self.provider.side_effect = ValueError("OpenRouter returned HTTP 401.")
        with self.assertRaises(ValueError):
            dispatch({**self.setup,"openrouter":"invalid"})
        self.assertEqual(AgentConfig.load().api_key("openrouter"),"fixture-provider")

    def test_fallback_and_partial_save(self):
        with patch("agent_cook.settings._keyring",side_effect=RuntimeError()):
            dispatch(self.setup)
        value = dispatch({**self.setup, "openrouter":"", "image":"", "exa":"", "clearExa":True})
        self.assertFalse(value["image"])
        self.assertFalse(value["sources"]["exa"])
        self.assertEqual(AgentConfig.load().api_key("openrouter"),"fixture-provider")

    def test_edit_both_catalogs_in_one_save(self):
        dispatch(self.setup)
        path = AgentConfig.load().path
        data = json.loads(path.read_text())
        data["models"]["chat"]["available"].append("extra")
        data["models"]["chat_apis"] = {"demo/chat":"responses", "extra":"responses"}
        path.write_text(json.dumps(data))
        edits = {"chat":{"add":["other/chat","other/chat"],"remove":["demo/chat"]},
                 "image":{"add":["other/image"],"remove":[]}}
        dispatch({**self.setup, "chat":"other/chat", "image":"", "modelChanges":edits})
        status = dispatch({"action":"status"})
        self.assertEqual(status["chats"], ["extra","other/chat"])
        self.assertEqual(status["images"], ["demo/img","other/image"])
        self.assertEqual((status["chat"],status["image"]), ("other/chat",""))
        self.assertEqual(AgentConfig.load().models.chat_apis, {"extra":"responses"})
        self.assertNotIn("fixture-", path.read_text())

    def test_reject_invalid_catalog_and_preserve_environment_overrides(self):
        dispatch(self.setup)
        before = AgentConfig.load().models
        for invalid in [None, {"unknown":{}}, {"chat":{"add":["bad id"],"remove":[]}},
                        {"image":{"add":"invalid","remove":[]}}]:
            with self.assertRaises(ValueError):
                dispatch({**self.setup, "modelChanges":invalid})
        with patch.dict(os.environ, OPENROUTER_MODEL="env/chat", OPENROUTER_IMAGE_MODEL="env/image"):
            status = dispatch({**self.setup, "modelChanges":{
                "chat":{"add":[],"remove":["demo/chat"]}, "image":{"add":[],"remove":["demo/img"]}}})
            self.assertEqual((status["chat"],status["image"]), ("env/chat","env/image"))
        self.assertEqual(AgentConfig.load().models, before)

    def test_oauth_and_env(self):
        with patch("agent_cook.desktop.connect_browser",return_value="browser"):
            dispatch({"action":"browser"})
        self.assertEqual(AgentConfig.load().api_key("openrouter"), "browser")
        with patch.dict(os.environ, OPENROUTER_API_KEY="secret"):
            with self.assertRaises(ValueError):
                dispatch(self.setup)
        self.assertEqual(AgentConfig.load().api_key("openrouter"), "browser")

    def test_runtime_checks_are_explicit_and_do_not_require_provider_credentials(self):
        from unittest.mock import AsyncMock
        with patch("agent_cook.desktop.NativeSandboxFactory.probe", new_callable=AsyncMock) as probe:
            self.assertTrue(dispatch({"action":"prepare","component":"sandbox"})["ready"])
            probe.assert_awaited_once()
        with patch("agent_cook.desktop.prepare_office") as office:
            dispatch({"action":"prepare","component":"office"})
            office.assert_called_once_with(desktop=True)
        self.provider.assert_not_called()

    def test_catalog_filters_each_kind_uses_draft_or_saved_key_and_does_not_save(self):
        import httpx
        dispatch(self.setup)
        catalog = {"data": [
            None, {}, {"id": "bad model"}, {"id": "a/chat", "supported_parameters": ["tools"]},
            {"id": "a/chat", "supported_parameters": ["tools"]},
            {"id": "b/vision", "architecture": {"input_modalities": ["image"], "output_modalities": ["text"]}},
            {"id": "c/image", "architecture": {"output_modalities": ["image"]}},
        ]}
        with patch("httpx.get", return_value=httpx.Response(200, json=catalog)) as get:
            self.assertEqual(dispatch(dict(action="models", kind="chat")), {"chats": ["a/chat"]})
            self.assertIn("supported_parameters=tools", get.call_args.args[0])
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer fixture-provider")
            get.return_value = httpx.Response(200, json={"data": [{"id": "c/image"}]})
            self.assertEqual(dispatch(dict(action="models", kind="image", openrouter="draft")), {"images": ["c/image"]})
            self.assertTrue(get.call_args.args[0].endswith("/images/models"))
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer draft")
        self.assertEqual(AgentConfig.load().api_key("openrouter"), "fixture-provider")

    def test_image_fallback_and_catalog_errors(self):
        import httpx
        image = dict(action="models", kind="image")
        with patch("httpx.get", side_effect=[
            httpx.Response(404), httpx.Response(200, json={"data": [
                {"id": "input", "architecture": {"output_modalities": ["text"]}},
                {"id": "output", "architecture": {"output_modalities": ["image"]}},
            ]}),
        ]) as get:
            self.assertEqual(dispatch(image), {"images": ["output"]})
            self.assertIn("output_modalities=image", get.call_args.args[0])
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])
        for code, message in [(401, "密钥"), (429, "频繁"), (200, "格式")]:
            with patch("httpx.get", return_value=httpx.Response(code, text="fixture-secret")):
                with self.assertRaisesRegex(ValueError, message) as error:
                    dispatch(image)
                self.assertNotIn("fixture-secret", str(error.exception))
        with patch("httpx.get", side_effect=httpx.ReadTimeout("secret")):
            with self.assertRaisesRegex(ValueError, "超时"):
                dispatch(image)
