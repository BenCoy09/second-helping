#!/usr/bin/env python3
"""Tiny local stand-in for the four Sprites connector gateways.
Lets you develop and test agent.py without spending any credits.
  python3 mock_gateway.py            # listens on :9100
  OLLAMA_URL=http://127.0.0.1:9100/ollama TAVILY_URL=http://127.0.0.1:9100/tavily \
  APIFY_URL=http://127.0.0.1:9100/apify PINECONE_URL=http://127.0.0.1:9100/pinecone \
  python3 agent.py run
"""
import hashlib
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

VECTORS = {}
INDEXES = []


def fake_vec(text):
    h = hashlib.sha256(text.encode()).digest()
    return [(b - 128) / 128 for b in (h * 32)[:1024]]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}

    def do_GET(self):
        p = self.path
        if p.endswith("/v1beta/models"):
            return self.send({"models": [{"name": "models/gemini-mock",
                              "supportedGenerationMethods": ["generateContent"]}]})
        if p.endswith("/api/tags"):
            return self.send({"models": [{"name": "gpt-oss:120b"}]})
        if "/v2/actor-runs/" in p:
            return self.send({"data": {"status": "SUCCEEDED"}})
        if "/v2/datasets/" in p and "/items" in p:
            return self.send([{"metadata": {"url": "https://apify.example/deep", "title": "Deep read result"},
                               "markdown": "A scholarship for developers. Closes soon."}])
        if p.endswith("/v2/actors?limit=1"):
            return self.send({"data": {"items": [{"name": "x"}]}})
        if p.endswith("/indexes"):
            return self.send({"indexes": [{"name": n} for n in INDEXES]})
        if "/indexes/" in p:
            return self.send({"status": {"ready": True}})
        self.send({"error": "nope"}, 404)

    def do_POST(self):
        p, b = self.path, self.body()
        if p.endswith("/search"):
            q = b["query"]
            return self.send({"results": [
                {"title": f"Hackathon {i}: {q[:30]}", "url": f"https://example.com/{abs(hash(q)) % 999}/{i}",
                 "content": f"Open call number {i}. Prize pool. Deadline Dec {10 + i}."} for i in range(4)]})
        if "run-sync" in p:  # the real Sprites Apify connector refuses this endpoint
            return self.send({"error": "endpoint is not supported by the Apify connector"}, 403)
        if "/v2/actors/" in p and p.endswith("/runs"):
            return self.send({"data": {"id": "run1", "defaultDatasetId": "ds1", "status": "READY"}}, 201)
        if ":generateContent" in p:
            parts = [x["text"] for x in b.get("systemInstruction", {}).get("parts", [])]
            parts += [x["text"] for c in b["contents"] for x in c["parts"]]
            text = " ".join(parts)
            if "first-draft" in text:
                out = {"draft": "Hello, I would love to apply."}
            else:
                h = int(hashlib.sha256(text.encode()).hexdigest(), 16)
                fit = 40 + h % 55
                if "skeptic" in text and h % 3 == 0:
                    fit = max(fit - 45, 5)
                out = {"fit": fit, "act_now": fit > 70, "why": "mock gemini", "deadline": "2099-12-31"}
            return self.send({"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]})
        if p.endswith("/api/chat"):
            text = " ".join(m["content"] for m in b["messages"])
            if "first-draft" in text:
                return self.send({"message": {"content": json.dumps({"draft": "Hello, I would love to apply."})}})
            h = int(hashlib.sha256(text.encode()).hexdigest(), 16)
            skeptic = "skeptic" in text
            fit = 40 + h % 55
            if skeptic and h % 3 == 0:
                fit = max(fit - 45, 5)  # force some disagreement so abstain triggers
            return self.send({"message": {"content": json.dumps(
                {"fit": fit, "act_now": fit > 70, "why": "mock reasoning", "deadline": "2099-12-31"})}})
        if p.endswith("/embed"):
            return self.send({"data": [{"values": fake_vec(i["text"])} for i in b["inputs"]]})
        if p.endswith("/indexes"):
            INDEXES.append(b["name"])
            return self.send({"name": b["name"]}, 201)
        if p.endswith("/vectors/upsert"):
            for v in b["vectors"]:
                VECTORS[v["id"]] = v
            return self.send({"upsertedCount": len(b["vectors"])})
        if p.endswith("/query"):
            return self.send({"matches": [{"id": v["id"], "metadata": v["metadata"]}
                                          for v in list(VECTORS.values())[: b["topK"]]]})
        self.send({"error": "nope"}, 404)


if __name__ == "__main__":
    print("mock gateway on :9100")
    HTTPServer(("127.0.0.1", 9100), H).serve_forever()
