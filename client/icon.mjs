import sharp from "sharp"
import {mkdir} from "node:fs/promises"
await mkdir("assets",{recursive:true})
const icon = '<svg width="1024" height="1024" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">'+
  '<rect width="64" height="64" fill="#163b34" rx="15"/>'+
  '<path d="M32 9 52 20.5 32 32 12 20.5Z" fill="#91efc9"/>'+
  '<path d="M12 25 30 35.5V55L12 44.5Z" fill="#39bf98"/>'+
  '<path d="M52 25 34 35.5V55L52 44.5Z" fill="#ebfff4"/></svg>'
await sharp(Buffer.from(icon)).png().toFile("assets/icon.png")
