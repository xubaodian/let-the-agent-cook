---
name: web-3d
description: Create interactive 3D websites, realistic simulations and games with headless Blender, baked lighting, animated glTF/GLB assets, Three.js or WebGL. Use for 3D scenes, physical motion and browser delivery.
---

# Interactive 3D

Keep the user's language, visual direction and requested controls. Work inside the project. If given an existing scene, preserve its coordinate system, inputs and useful assets. Clarify any speculative reconstruction in the work's notes. Keep the experience self-contained, with no AI inference, provider keys, secondary model calls, delegation or generated-media APIs.

## First shot

1. Inspect the workspace and run `["blender","--version"]` with run_command. Only the native desktop/CLI integrates a local Blender install. If unavailable, explain how to install from blender.org and check it in the local runtime panel. Continue with usable supplied assets or procedural geometry and leave a runnable Blender build script. Never run outside the sandbox. Do not claim a bake or export that did not run.
2. Pick an identifiable near-field view, a wider view and a second angle that shows real parallax. Establish metres, reference dimensions, a plausible lens and the light source. Get the nearest surface and one moving subject right before duplicating geometry. Compare the same landmark after camera movement. Avoid billboard sets, photographic cutouts, fake buttons and prerecorded navigation.
3. Write a reproducible bpy script. Run `["blender","--background","--python","build_scene.py"]` with up to 300 seconds per command. Put script arguments after `--`. The runtime supplies a clean profile and nonzero Python error exit. Keep outputs relative to the working directory. Split long jobs by tile, clip or light map. A small working example is in `scripts/landing.py` next to this file. Use its actual mounted path from the catalog.
4. Use bevels and detailed silhouettes at arm's length, authored scale and roughness, clean UVs, normal maps, contact shadows and local reflection cues. Separate sRGB colour maps from linear data. For baked illumination use Cycles, a non-overlapping second UV set and an explicit light-map manifest for the web runtime. Keep direct moving shadows dynamic and avoid baking the same lighting twice. Verify all shader effects in the browser, since arbitrary Blender nodes do not export to glTF.
5. For people or animals, rig meshes, align animation contacts to footfalls and grip points, blend clips on transitions, and test weight transfer at slow speed. Drive collisions and swimming from fixed simulation steps. Seed replayable simulations and record time and input. Camera changes must preserve the result.

## Build, check, deliver

- Export GLB with embedded buffers and local textures. Check the header, mesh count, scale, clip names and bounding box. Keep source .blend, scripts, asset licences and private inputs out of the public build. Compress textures, instance repeated meshes and split heavy scenes into independently loadable GLBs below 25 MiB each.
- Build a static HTML entry with relative paths. Bundle the renderer, loaders, WASM, fonts and worker scripts locally. Use install_dependencies for missing npm packages. Use a production build with no CDN, backend, eval, external APIs or tracking. Prefer fewer draws and lower reflection resolution on mobile. Provide touch equivalents, pause/resume and graceful WebGL failure handling.
- Use playwright on the built HTML. Wait for a visible ready indicator, exercise inputs, check page_errors, capture a real screenshot and verify assets load. Check desktop and narrow layouts. If a target cannot be checked, say so. Verify controls still work with only local assets. Do not present a Blender still as the web result.
- For a multi-file desktop preview, use publish_artifact if available to make a **local draft only** with the entry, every required asset under it, and the screenshot as cover. Submit its .publish.zip via submit_results with the requested sources and notes. Limit the draft to 128 MiB compressed, 192 MiB expanded including metadata, 1,024 site files and a 4 MiB cover. A self-contained single HTML can also be submitted directly. Creating a preview never authorizes request_publication, upload, gallery listing or release. Follow the deploy instructions only on a separate explicit request.
