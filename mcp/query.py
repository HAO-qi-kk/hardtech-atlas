#!/usr/bin/env python3
"""HardTech Atlas 查询层：本地 data/api 或远程 GitHub Pages api/。纯标准库，无网络亦可测本地逻辑。"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

DEFAULT_API_URL = "https://hao-qi-kk.github.io/hardtech-atlas/api"
USER_AGENT = "hardtech-atlas-mcp/1.0 (stdlib urllib)"
SIGNAL_TYPES = (
    "funding",
    "mass_production_or_design_win",
    "tech_breakthrough",
    "policy",
)


def _read_json_file(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fetch_json(url: str, timeout: float = 30.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class AtlasStore:
    def __init__(self, root: Path | None = None, api_url: str | None = None):
        self.root = Path(root) if root else Path(__file__).resolve().parent.parent
        env_url = os.environ.get("HARDTECH_ATLAS_API_URL", "").strip()
        self.api_url = (api_url or env_url or "").rstrip("/")
        self.remote = bool(self.api_url)
        self._cache: dict[str, object] = {}

    def _local_api(self, rel: str):
        path = self.root / "api" / rel
        if path.exists():
            return _read_json_file(path)
        return None

    def _remote(self, rel: str):
        return _fetch_json(self.api_url + "/" + rel.lstrip("/"))

    def get_api(self, rel: str):
        if rel in self._cache:
            return self._cache[rel]
        data = None
        if self.remote:
            data = self._remote(rel)
        else:
            data = self._local_api(rel)
        self._cache[rel] = data
        return data

    def load_manifest(self) -> dict:
        if not self.remote:
            p = self.root / "data" / "manifest.json"
            if p.exists():
                return _read_json_file(p)
        tracks = self.get_api("tracks.json") or {}
        return {"tracks": tracks.get("tracks") or [], "updatedAt": tracks.get("generated_at") or ""}

    def load_track(self, track_id: str) -> dict | None:
        if not self.remote:
            p = self.root / "data" / "tracks" / f"{track_id}.json"
            if p.exists():
                return _read_json_file(p)
        doc = self.get_api(f"tracks/{track_id}.json")
        if not doc:
            return None
        if "nodes" in doc and "id" in doc:
            return doc
        track = dict(doc.get("track") or {})
        track["nodes"] = doc.get("nodes") or []
        return track

    def load_updates(self) -> dict:
        if not self.remote:
            p = self.root / "data" / "updates.json"
            if p.exists():
                return _read_json_file(p)
        index = self.get_api("index.json") or {}
        signals = []
        for month in index.get("months") or []:
            doc = self.get_api(f"signals/by-month/{month}.json") or {}
            signals.extend(doc.get("signals") or [])
        if not signals:
            latest = self.get_api("signals/latest.json") or {}
            signals = list(latest.get("signals") or [])
        signals.sort(key=lambda s: (s.get("date") or "", s.get("id") or ""), reverse=True)
        return {"lastUpdated": index.get("generated_at") or "", "signals": signals}

    def load_companies(self) -> list[dict]:
        doc = self.get_api("companies.json")
        if doc and doc.get("companies"):
            return list(doc["companies"])
        if self.remote:
            return []
        # 本地尚未生成 api/ 时，从 tracks + ecosystem 现场拼一份
        companies = []
        manifest = self.load_manifest()
        for item in manifest.get("tracks") or []:
            tid = item["id"] if "id" in item else item.get("id")
            tr = self.load_track(tid)
            if not tr:
                continue
            for node in tr.get("nodes") or []:
                comps = node.get("companies") or {}
                for bucket in ("overseas", "domesticListed", "domesticPrivate"):
                    for name in comps.get(bucket) or []:
                        companies.append({
                            "name": name,
                            "code": "",
                            "ticker": "",
                            "board": bucket,
                            "nodeIds": [node["id"]],
                            "trackIds": [tid],
                            "kind": "curated",
                        })
        eco_path = self.root / "data" / "ecosystem_companies.json"
        if eco_path.exists():
            eco = _read_json_file(eco_path)
            fields = eco.get("fields") or []
            boards = (eco.get("lookups") or {}).get("boards") or []
            node_track = {}
            for item in manifest.get("tracks") or []:
                tr = self.load_track(item["id"])
                if not tr:
                    continue
                for n in tr.get("nodes") or []:
                    node_track[n["id"]] = tr["id"]
            for nid, rows in (eco.get("nodes") or {}).items():
                for row in rows:
                    rec = dict(zip(fields, row))
                    board = rec.get("board")
                    if isinstance(board, int) and 0 <= board < len(boards):
                        board = boards[board]
                    companies.append({
                        "name": rec.get("name") or "",
                        "code": rec.get("code") or "",
                        "ticker": rec.get("code") or "",
                        "board": board or "",
                        "nodeIds": [nid],
                        "trackIds": [node_track.get(nid, "")] if node_track.get(nid) else [],
                        "kind": "ecosystem",
                    })
        return companies

    def list_tracks(self) -> dict:
        manifest = self.load_manifest()
        tracks = []
        for item in manifest.get("tracks") or []:
            tid = item["id"]
            tr = self.load_track(tid) or {}
            tracks.append({
                "id": tid,
                "code": item.get("code") or tr.get("code"),
                "name": item.get("name") or tr.get("name"),
                "shortName": item.get("shortName") or tr.get("shortName"),
                "nodeCount": item.get("nodeCount") or len(tr.get("nodes") or []),
                "summary": item.get("summary") or tr.get("overview") or "",
            })
        return {"count": len(tracks), "tracks": tracks}

    def get_track(self, track_id: str) -> dict:
        tr = self.load_track(track_id)
        if not tr:
            return {"error": f"unknown track_id: {track_id}"}
        nodes = [
            {
                "id": n.get("id"),
                "name": n.get("name"),
                "enName": n.get("enName"),
                "layer": n.get("layer"),
                "oneLiner": n.get("oneLiner"),
                "domesticStatus": n.get("domesticStatus"),
                "techBarrier": n.get("techBarrier"),
                "vcOpportunity": n.get("vcOpportunity"),
            }
            for n in tr.get("nodes") or []
        ]
        return {
            "id": tr.get("id"),
            "code": tr.get("code"),
            "name": tr.get("name"),
            "overview": tr.get("overview") or tr.get("summary"),
            "nodeCount": len(nodes),
            "nodes": nodes,
        }

    def get_node(self, node_id: str) -> dict:
        if not self.remote:
            api_node = self._local_api(f"nodes/{node_id}.json")
            if api_node:
                return api_node
        else:
            try:
                return self.get_api(f"nodes/{node_id}.json")
            except Exception:
                pass
        manifest = self.load_manifest()
        updates = self.load_updates()
        for item in manifest.get("tracks") or []:
            tr = self.load_track(item["id"])
            if not tr:
                continue
            for n in tr.get("nodes") or []:
                if n.get("id") == node_id:
                    sigs = [s for s in updates.get("signals") or [] if s.get("nodeId") == node_id]
                    return {"trackId": tr.get("id"), "trackName": tr.get("name"), "node": n, "signals": sigs}
        return {"error": f"unknown node_id: {node_id}"}

    def search_companies(self, query: str, track_id: str | None = None) -> dict:
        q = (query or "").strip().lower()
        hits = []
        for c in self.load_companies():
            blob = " ".join([
                str(c.get("name") or ""),
                str(c.get("code") or ""),
                str(c.get("ticker") or ""),
                str(c.get("board") or ""),
            ]).lower()
            if q and q not in blob:
                continue
            if track_id and track_id not in (c.get("trackIds") or []):
                continue
            hits.append(c)
        hits.sort(key=lambda x: (x.get("name") or "", x.get("code") or ""))
        return {"query": query, "track_id": track_id, "count": len(hits), "companies": hits[:100]}

    def get_signals(
        self,
        track_id: str | None = None,
        node_id: str | None = None,
        company: str | None = None,
        signal_type: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
    ) -> dict:
        try:
            limit = int(limit or 50)
        except (TypeError, ValueError):
            limit = 50
        limit = max(1, min(limit, 200))
        company_nodes = set()
        if company:
            found = self.search_companies(company, track_id)
            for c in found.get("companies") or []:
                company_nodes.update(c.get("nodeIds") or [])
        out = []
        for s in self.load_updates().get("signals") or []:
            if track_id and s.get("trackId") != track_id:
                continue
            if node_id and s.get("nodeId") != node_id:
                continue
            if company:
                blob = f"{s.get('title') or ''} {s.get('summary') or ''}"
                if company.lower() not in blob.lower() and s.get("nodeId") not in company_nodes:
                    continue
            if signal_type:
                if signal_type == "legacy":
                    if not (s.get("legacy") or not s.get("signal_type")):
                        continue
                elif s.get("signal_type") != signal_type:
                    continue
            date = s.get("date") or ""
            if since and date < since:
                continue
            if until and date > until:
                continue
            out.append(s)
        return {
            "count": len(out[:limit]),
            "total_matched": len(out),
            "limit": limit,
            "signals": out[:limit],
        }

    def search(self, query: str) -> dict:
        q = (query or "").strip().lower()
        if not q:
            return {"query": query, "tracks": [], "nodes": [], "companies": [], "signals": []}
        tracks = []
        nodes = []
        for item in self.list_tracks().get("tracks") or []:
            blob = f"{item.get('id')} {item.get('name')} {item.get('shortName')} {item.get('summary')}".lower()
            if q in blob:
                tracks.append(item)
            tr = self.load_track(item["id"]) or {}
            for n in tr.get("nodes") or []:
                nblob = f"{n.get('id')} {n.get('name')} {n.get('enName')} {n.get('oneLiner')}".lower()
                if q in nblob:
                    nodes.append({
                        "trackId": item["id"],
                        "id": n.get("id"),
                        "name": n.get("name"),
                        "oneLiner": n.get("oneLiner"),
                    })
        companies = self.search_companies(query).get("companies") or []
        signals = []
        for s in self.load_updates().get("signals") or []:
            blob = f"{s.get('title') or ''} {s.get('summary') or ''} {s.get('nodeId') or ''}".lower()
            if q in blob:
                signals.append(s)
            if len(signals) >= 30:
                break
        return {
            "query": query,
            "tracks": tracks[:20],
            "nodes": nodes[:30],
            "companies": companies[:30],
            "signals": signals,
        }


def make_store(root: str | None = None, api_url: str | None = None) -> AtlasStore:
    root_env = os.environ.get("HARDTECH_ATLAS_ROOT")
    return AtlasStore(root=Path(root or root_env) if (root or root_env) else None, api_url=api_url)
