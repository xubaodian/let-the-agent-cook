const { app, BrowserWindow, dialog, session, shell } = require("electron")
const { spawn } = require("node:child_process")
const { randomBytes } = require("node:crypto")
const path = require("node:path")

let child
function startService() {
  const token = randomBytes(32).toString("hex")
  const agent = path.resolve(__dirname, "../../agent")
  const python = path.join(agent, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python")
  const args = ["-m", "agent_cook", "serve", "--local", "--port", "0",
    "--client-dir", path.resolve(__dirname, "../dist"), "--data-dir", path.join(app.getPath("userData"), "service")]
  child = spawn(python, args, {cwd: agent, env: {...process.env, AGENT_COOK_SERVER_TOKEN: token},
    stdio: ["ignore", "ignore", "pipe"], windowsHide: true})
  return new Promise((resolve, reject) => {
    let log = ""
    child.stderr.on("data", data => {
      log = (log + data).slice(-4000)
      const url = log.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+) \(/)
      if (url) resolve({url: url[1], token})
    })
    child.on("error", reject)
    child.on("exit", () => reject(new Error("请先安装 agent 并配置模型。\n" + log.slice(-600))))
  })
}

async function open() {
  const target = process.argv.includes("--local") ? await startService() :
    {url: process.env.AGENT_COOK_URL || "http://127.0.0.1:8000"}
  const origin = new URL(target.url)
  if (origin.protocol !== "https:" && !(origin.protocol === "http:" &&
      ["127.0.0.1", "localhost"].includes(origin.hostname))) throw Error("远程服务需要 HTTPS")
  const page = origin.origin + "/app/"
  const win = new BrowserWindow({width: 1440, height: 920, minWidth: 840, minHeight: 580,
    backgroundColor: "#fafaf9", autoHideMenuBar: true,
    webPreferences: {nodeIntegration: false, contextIsolation: true, sandbox: true, webviewTag: false}})
  session.defaultSession.setPermissionRequestHandler((wc, permission, done, details) => {
    done(wc === win.webContents && permission === "notifications" && details.isMainFrame && wc.getURL() === page)
  })
  win.webContents.on("will-navigate", (event, url) => { if (url !== page) event.preventDefault() })
  win.webContents.setWindowOpenHandler(({url}) => {
    if (url.startsWith("https://")) shell.openExternal(url)
    return {action: "deny"}
  })
  await win.loadURL(page)
  if (target.token) {
    if (win.webContents.getURL() !== page) throw Error("Unexpected service redirect")
    await win.webContents.executeJavaScript("sessionStorage.setItem('cook.token'," + JSON.stringify(target.token) + ")")
    win.reload()
  }
}
app.whenReady().then(open).catch(err => {
  dialog.showErrorBox("无法打开 Agent Cook", err.message)
  app.quit()
})
app.on("window-all-closed", () => app.quit())
app.on("will-quit", () => child?.kill())
