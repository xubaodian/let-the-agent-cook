---
name: deploy
description: Prepare an HTML site, static browser game or PowerPoint for a public URL or a showcase listing. Use only for explicit deployment, publishing or gallery requests.
---

# Publish a finished work

1. Make a clean static build in the workspace. Use static-site for HTML and games or pptx for a presentation. Exclude secrets, source maps, build configuration, raw input, transcripts and private metadata. Browser code is public. Remove personal information from slides, notes and embedded data.
2. Verify the actual entry in Playwright and capture a PNG. For games, test start, input and restart and mention the controls in the summary. For slides, check every rendered page. Keep local links relative to the HTML directory. Do not depend on an API key in the client.
3. Call publish_artifact with kind (website, game or slides), a short lowercase hyphenated slug, a title, a summary, and entry. For HTML include every static dependency in assets using workspace paths under the entry folder. Pass the verified screenshot as cover. For slides pass the PPTX entry. Only set include_original when the owner requested a downloadable source. Never request or handle service credentials in a task.
4. Submit the resulting .publish.zip via submit_results with the requested local deliverables. Describe the checks and the contents. The host publishes only after the owner reviews the file list and destination. Explain the 发布 action on the delivery card or agent-cook publish <file.publish.zip>. For a showcase request mention the 收录到作品展 option and the separate GitHub PR. Never claim the draft is live.
