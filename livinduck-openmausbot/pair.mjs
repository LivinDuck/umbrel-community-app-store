import http from "node:http";
import {execFile} from "node:child_process";
import {createHash, timingSafeEqual} from "node:crypto";
import {promisify} from "node:util";

const run = promisify(execFile);
const digest = value => createHash("sha256").update(value).digest();
if (!process.env.APP_PASSWORD) throw new Error("Umbrel app password missing");
const password = digest(process.env.APP_PASSWORD);
delete process.env.APP_PASSWORD;
const page = `<!doctype html><html lang="en"><meta name="viewport" content="width=device-width">
<title>Connect to OpenMausBot</title><style>body{color-scheme:light dark;font:1rem system-ui;max-width:28rem;margin:12vh auto;padding:1rem}input,button{font:inherit;padding:.6rem;margin:.4rem 0}</style>
<h1>Connect to OpenMausBot</h1><p>Enter the app password shown by Umbrel to pair this browser.</p>
<form method="post" action="/setup"><label>App password<br><input type="password" name="password" autocomplete="current-password" required></label><br><button>Pair this browser</button></form><p><a href="/">Open an existing session</a></p></html>`;
http.createServer(async (req,res) => {
  res.setHeader("Cache-Control","no-store");
  res.setHeader("Referrer-Policy","no-referrer");
  if (req.url !== "/setup") return res.writeHead(404).end();
  if (req.method === "GET") {
    if (/\bomb_session_[^=;]+=/.test(req.headers.cookie || "")) return res.writeHead(303,{Location:"/"}).end();
    return res.writeHead(200,{"Content-Type":"text/html; charset=utf-8"}).end(page);
  }
  if (req.method !== "POST" || req.headers.origin !== "https://" + req.headers.host) return res.writeHead(403).end();
  try {
    let body = "";
    for await (const chunk of req) {
      body += chunk;
      if (body.length > 4096) return res.writeHead(413).end();
    }
    if (!timingSafeEqual(password,digest(new URLSearchParams(body).get("password") || ""))) return res.writeHead(403).end("Incorrect app password. Go back to try again.");
    const {stdout} = await run("openmausbot",["pair"],{timeout:15000});
    const code = stdout.match(/\/pair#code=([a-z0-9-]+)/i)?.[1];
    if (!code) throw new Error();
    return res.writeHead(303,{Location:"/pair#code="+code}).end();
  } catch {
    return res.writeHead(503).end("Pairing is unavailable. Check that OpenMausBot is running and try again.");
  }
}).listen(8798,"127.0.0.1");
