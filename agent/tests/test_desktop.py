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
