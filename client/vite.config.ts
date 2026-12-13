import {defineConfig} from "vite"

export default defineConfig({
  base: "./",
  server: { host: "127.0.0.1", proxy: {"/v1": "http://127.0.0.1:8000"} }
})
