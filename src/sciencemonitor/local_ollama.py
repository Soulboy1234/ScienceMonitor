"""Ollama always stays on this host. Other backends are optional per installation."""
from __future__ import annotations

from http.client import HTTPConnection
import json
from urllib.parse import urlsplit

DEFAULT_ENDPOINT = "http://127.0.0.1:11434/api/chat"


def _port(endpoint):
    parsed = urlsplit(endpoint or DEFAULT_ENDPOINT)
    if (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}
            or parsed.username is not None or parsed.password is not None
            or parsed.path != "/api/chat" or parsed.query or parsed.fragment or parsed.port == 0):
        raise ValueError("仅允许本机 Ollama 的 HTTP /api/chat 地址。")
    return parsed.port or 80


def validate_local_analysis(config, provider=None):
    if (provider or config.get("provider")) != "ollama_api":
        if config.get("local_ollama_only"):
            raise ValueError("当前项目只允许本机 Ollama 生成解读、总结和周报。")
        return
    settings = config.get("ollama_api", {})
    model = str(settings.get("model") or "").strip()
    if not model or "cloud" in model.casefold():
        raise ValueError("请选择已安装在本机的 Ollama 模型。")
    _port(settings.get("base_url"))


def _names(model):
    return {model} if ":" in model.split("/")[-1] else {model, model + ":latest"}


def is_installed(entry, model):
    return (entry.get("name") in _names(model) and entry.get("model", model) in _names(model)
            and entry.get("size", 0) > 0 and bool(entry.get("digest"))
            and not entry.get("remote_model") and not entry.get("remote_host")
            and "cloud" not in model.casefold())


def _digest(conn, model):
    conn.request("GET", "/api/tags")
    response = conn.getresponse()
    if response.status != 200:
        raise RuntimeError("无法核验本机 Ollama 已安装模型列表。")
    entries = json.loads(response.read()).get("models", [])
    versions = {m["digest"] for m in entries if is_installed(m, model)}
    if len(versions) != 1:
        raise RuntimeError("未找到摘要唯一的本机 Ollama 模型，已停止，未发送论文内容。")
    return versions.pop()


def installed_digest(endpoint, model, timeout=10):
    conn = HTTPConnection("127.0.0.1", _port(endpoint), timeout=timeout)
    try:
        return _digest(conn, model)
    finally:
        conn.close()


def chat(endpoint, payload, timeout, *, expected_digest=""):
    """No proxy, DNS lookup of a remote hostname, redirects or pull-on-demand."""
    conn = HTTPConnection("127.0.0.1", _port(endpoint), timeout=timeout)
    try:
        model = payload["model"]
        digest = _digest(conn, model)
        if expected_digest and expected_digest != digest:
            raise RuntimeError("本机 Ollama 模型摘要已更改，已停止发送。")
        conn.request("POST", "/api/chat", body=json.dumps(payload).encode(),
                     headers={"Content-Type":"application/json", "Accept":"application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"本机 Ollama 请求失败，HTTP {response.status}。")
        result = json.loads(response.read())
        if (result.get("model") not in _names(model) or result.get("digest", digest) != digest
                or result.get("remote_model") or result.get("remote_host")):
            raise RuntimeError("本机 Ollama 返回模型与请求不一致。")
        result["model_digest"] = digest
        return result
    finally:
        conn.close()
