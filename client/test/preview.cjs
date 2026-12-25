const {test}=require("node:test")
const assert=require("node:assert/strict")
const {readSite,serve}=require("../electron/preview.cjs")

test("preview reads one authenticated delivery and only serves the selected files",async()=>{
  const target={url:"http://localhost",token:"fixture"}
  const request=async(url,opts)=>{
    assert.equal(url,"http://localhost/v1/runs/run/artifacts/a-1/web-preview")
    assert.equal(opts.headers.Authorization,"Bearer fixture")
    assert.equal(opts.redirect,"error")
    const form=new FormData()
    form.append("index.html",new Blob(["<script>window.loaded=true</script>"],{type:"text/html"}),"asset")
    form.append("assets/渡口.glb",new Blob(["glTF"],{type:"model/gltf-binary"}),"asset")
    return new Response(form)
  }
  await assert.rejects(readSite(request,target,{run:"../outside",artifact:"a-1"}))
  const files=await readSite(request,target,{run:"run",artifact:"a-1"})
  const get=(path,method="GET")=>serve(files,"local",{url:"cook-preview://local/"+path,method})
  assert.match(get("").headers.get("Content-Security-Policy"),/default-src 'none'/)
  assert.equal(get("index.html").headers.has("Authorization"),false)
  const model=get("assets/%E6%B8%A1%E5%8F%A3.glb?t=1")
  assert.equal(model.headers.get("Content-Type"),"model/gltf-binary")
  assert.equal(await model.text(),"glTF")
  assert.equal(get("index.html","POST").status,403)
  assert.equal(get("%").status,400)
  assert.equal(get("v1/models").status,404)
  for(const url of ["cook://desktop/v1/models","https://example.org/","file:///tmp/foo","cook-preview://other/"]){
    assert.equal(serve(files,"local",{url,method:"GET"}).status,403)
  }
})
