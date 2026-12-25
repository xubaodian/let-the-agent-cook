"""Provider boundaries, with recorded-shaped HTTP fixtures. Never use paid credentials."""
import base64
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx

from agent_cook.core.types import AgentSpec
from agent_cook.desktop import dispatch
from agent_cook.events.journal import RunEvents
from agent_cook.model.chatgpt_auth import ChatGPTSession
from agent_cook.model.images import ImageGenerationError
from agent_cook.model.openai_images import OpenAIImageGenerator, image_size
from agent_cook.runner import run_task
from agent_cook.settings import AgentConfig
from test_direct_providers import completed, sse
from test_image_tools import _PNG
from test_workspace_tools import WorkerFixture


IMAGE = "gpt-image-2.5-flare"
ROUTED = "openai/" + IMAGE


class ImageSelection(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("agent_cook.settings.settings_directory", return_value=self.root))
        self.enterContext(patch("agent_cook.settings._keyring", side_effect=RuntimeError()))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_model_discovery_and_save_use_project_without_router(self):
        response = httpx.Response(200, json={"data": [{"id": v} for v in (
            "gpt-test", IMAGE, "gpt-image-2.5-sunburst", IMAGE, ROUTED, "dall-e-3", "gpt-audio"
        )]})
        with patch("httpx.get", return_value=response) as get, patch("agent_cook.desktop.discover") as router:
            project = dict(provider="openai", openai="test-project")
            images = dispatch(dict(project, action="models", kind="image"))
            self.assertEqual(images["images"], ["gpt-image-2.5-sunburst", IMAGE])
            self.assertEqual(dispatch(dict(project, action="models", kind="chat"))["chats"], ["gpt-test"])
            save = dict(project, action="save", chat="gpt-test", image=IMAGE, turns=300)
            saved = dispatch(save)
            self.assertEqual(saved["image"], IMAGE)
            self.assertIsNone(saved["sources"]["openrouter"])
            self.assertNotIn("test-project", json.dumps(saved))
            for call in get.call_args_list:
                self.assertEqual(call.args[0], "https://api.openai.com/v1/models")
                self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer test-project")
            with self.assertRaisesRegex(ValueError, "OpenRouter"):
                dispatch(dict(save, image=ROUTED))
            with self.assertRaisesRegex(ValueError, "未提供"):
                dispatch(dict(save, image="gpt-image-99"))
            with self.assertRaisesRegex(ValueError, "只能用于生图"):
                dispatch(dict(save, chat=IMAGE))
            with self.assertRaisesRegex(ValueError, "OpenRouter"):
                dispatch(dict(save, modelChanges={"image":{"add":[ROUTED],"remove":[]}}))
            self.assertEqual(AgentConfig.load().catalog().image.default, IMAGE)
            router.assert_not_called()

    def test_legacy_profiles_never_enable_images_or_switch_billing(self):
        slot = "a" * 32
        previous = {"chat":{"available":["gpt-test"]},"image":{"default":ROUTED,"available":[ROUTED]}}
        (self.root/"agent-cook.json").write_text(json.dumps({
            "api_keys":{"openrouter":"test-router"}, "chatgpt_account":slot,
            "models":previous, "provider_models":{"openai":previous, "chatgpt-"+slot:previous}
        }))
        for provider in ("openai", "chatgpt"):
            profile = dispatch(dict(action="profile", provider=provider))
            self.assertEqual((profile["image"],profile["images"]), ("",[]))
        self.assertEqual(dispatch(dict(action="profile", provider="openrouter"))["image"], ROUTED)
        with patch.object(ChatGPTSession,"access",side_effect=AssertionError("No token needed")):
            self.assertEqual(dispatch(dict(action="models",provider="chatgpt",kind="image")),{"images":[]})

    def test_requested_sizes_obey_api_limits(self):
        self.assertEqual(image_size(IMAGE,None,None),"auto")
        self.assertEqual(image_size("gpt-image-1","9:16","4K"),"1024x1536")
        self.assertEqual(image_size(IMAGE,"16:9","4K"),"3840x2160")
        with self.assertRaises(ImageGenerationError):
            image_size(IMAGE,"4:1",None)
        for ratio in ["1:1","2:3","3:1","1:3","9:16","5:4"]:
            for tier in ["512","768","1K","1.5K","2K","4K"]:
                x,y=map(int,image_size(IMAGE,ratio,tier).split("x"))
                self.assertTrue(x % 16 == y % 16 == 0 and max(x,y)<=3840)
                self.assertTrue(655360 <= x*y <= 8294400 and 1/3 <= x/y <= 3)


class NativeImages(unittest.IsolatedAsyncioTestCase):
    async def test_plan_never_registers_generate_image_even_for_stale_job(self):
        with patch("agent_cook.runner.run_agent", new_callable=AsyncMock) as run, \
             patch("agent_cook.runner._router_client",side_effect=AssertionError("Unexpected OpenRouter request")):
            await run_task(AgentSpec(model="gpt-test"),"hello",ChatGPTSession(Path("."),"demo"),
                           object(),{},events=RunEvents(),artifact_dir=Path("."),
                           provider="chatgpt", image_model=ROUTED)
            self.assertNotIn("generate_image",run.await_args.args[0].tool_names)

    async def test_no_billing_retry_redirect_or_free_form_error(self):
        for error in (httpx.ReadTimeout("private"), httpx.Response(403,json={"error":{"message":"private"}}),
                      httpx.Response(307,headers={"Location":"https://untrusted.invalid/"}),
                      httpx.Response(200,json={"data":[{"b64_json":"!!!"}]})):
            seen = []
            def respond(request):
                seen.append(request)
                if isinstance(error, Exception):
                    raise error
                return error
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond),follow_redirects=True) as http:
                generator=OpenAIImageGenerator(http,"test-project",IMAGE)
                with self.assertRaises(ImageGenerationError) as caught:
                    await generator.generate("skyline")
                self.assertNotIn("private",str(caught.exception))
                self.assertEqual(len(seen),1)

    @unittest.skipUnless(os.name=="posix", "Linux workspace worker")
    async def test_responses_to_image_and_back_to_workspace_with_single_key(self):
        trace,requests=[],[]
        def respond(req):
            requests.append(req.url.path)
            self.assertEqual(req.url.host, "api.openai.com")
            self.assertEqual(req.headers["Authorization"], "Bearer test-project")
            body=json.loads(req.content)
            if req.url.path=="/v1/images/generations":
                self.assertEqual(body,dict(model=IMAGE,prompt="Skyline",n=1,size="1536x864"))
                return httpx.Response(200,json={"data":[{"b64_json":_PNG}],
                    "usage":{"input_tokens":12,"output_tokens":25}})
            self.assertEqual(req.url.path,"/v1/responses")
            if len(requests)==1:
                self.assertIn("generate_image",[tool["name"] for tool in body["tools"]])
                return sse(completed([{"type":"function_call","name":"generate_image","call_id":"img",
                    "arguments":json.dumps({"prompt":"Skyline","aspect_ratio":"16:9"})}]))
            last=body["input"][-1]
            if last.get("call_id")=="img":
                out=json.loads(last["output"])
                self.assertEqual(out["model"],IMAGE)
                self.assertEqual((workspace/out["path"]).read_bytes(),base64.b64decode(_PNG))
                return sse(completed([{"type":"function_call","name":"submit_results","call_id":"submit",
                    "arguments":json.dumps({"paths":[out["path"]]})}]))
            return sse(completed([{"type":"message","content":[{"type":"output_text","text":"Ready"}]}]))
        with TemporaryDirectory() as directory:
            root=Path(directory)
            workspace=root/"workspace"
            workspace.mkdir()
            http=httpx.AsyncClient(transport=httpx.MockTransport(respond))
            with patch("agent_cook.runner.AsyncClient",return_value=http), \
                 patch("agent_cook.runner._router_client",side_effect=AssertionError("wrong provider")):
                result=await run_task(AgentSpec(model="gpt-test",max_model_turns=4),"Make a cover","test-project",
                    WorkerFixture(workspace),{},events=RunEvents(trace.append),artifact_dir=root/"out",
                    provider="openai",image_model=IMAGE,continuation=False)
            self.assertEqual(len(result.artifacts),1)
            self.assertEqual(requests.count("/v1/images/generations"),1)
            image_events=[event.data for event in trace if event.type=="image.usage"]
            self.assertEqual(len(image_events),1)
            usage=image_events[0]["usage"]
            self.assertEqual((usage["provider"],usage["total"],usage["api"]),("openai",37,"images"))
            self.assertNotIn("test-project",str(trace))
            self.assertNotIn(_PNG,str(trace))
