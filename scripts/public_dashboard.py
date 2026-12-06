"""Serve only one externally shared Grafana dashboard for a Cloudflare tunnel."""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import httpx


def serve(token,port):
    if not re.fullmatch(r"[A-Za-z0-9-]{16,80}",token):
        raise ValueError("Invalid public dashboard token")
    dashboard="/public-dashboards/"+token
    api="/api/public/dashboards/"+token
    upstream=httpx.Client(base_url="http://127.0.0.1:3000",timeout=30,trust_env=False)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.forward()

        def do_POST(self):
            self.forward()

        def log_message(self,*args):
            pass

        def forward(self):
            target=urlsplit(self.path)
            if target.scheme or target.netloc or target.fragment:
                return self.send_error(404)
            path=target.path
            if self.command=="GET" and path=="/":
                self.send_response(302)
                self.send_header("Location",dashboard)
                self.end_headers()
                return
            public_read=(path==dashboard or path==api or path.startswith("/public/") or
                         path.startswith(api+"/"))
            public_query=re.fullmatch(re.escape(api)+r"/panels/[0-9]+/query",path)
            if (".." in path or "%" in path or "\\" in path or "//" in path or
                not ((self.command=="GET" and public_read) or (self.command=="POST" and public_query))):
                return self.send_error(404)
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<=size<=65536:
                    return self.send_error(413)
                route=path+("?"+target.query if target.query else "")
                res=upstream.request(self.command,route,content=self.rfile.read(size) if size else None,
                                     headers={"Content-Type":"application/json"})
                self.send_response(res.status_code)
                self.send_header("Content-Type",res.headers.get("Content-Type","application/octet-stream"))
                self.send_header("Content-Length",str(len(res.content)))
                self.end_headers()
                self.wfile.write(res.content)
            except (httpx.HTTPError,ValueError):
                self.send_error(502)

    ThreadingHTTPServer(("127.0.0.1",port),Handler).serve_forever()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("token")
    p.add_argument("--port",type=int,default=36791)
    args=p.parse_args()
    serve(args.token,args.port)

