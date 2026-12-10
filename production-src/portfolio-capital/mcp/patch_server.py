#!/usr/bin/env python3
"""Add registration to an exact existing server source without replacing legacy code."""
import argparse
import ast
import hashlib
import os
from pathlib import Path

ANCHOR=b'\nif __name__ == "__main__":\n    mcp.run(transport="streamable-http")'
INSERT=b'\n# ATLAS_CAPITAL_MCP_EXTENSION_V1\nfrom capital_tools import register_capital_tools\nfrom operational import analyze_portfolio\n\nregister_capital_tools(mcp, browser_request, audited, analyze_portfolio)\n\n'
def patch(original):
    if len(original)>1024*1024:raise ValueError("SERVER_TOO_LARGE")
    if original.count(ANCHOR)!=1 or b"ATLAS_CAPITAL_MCP_EXTENSION_V1" in original or b"register_capital_tools" in original:
        raise ValueError("UNRECOGNIZED_OR_ALREADY_EXTENDED_SERVER")
    if not all(x in original for x in (b"register_status_tools(mcp)",b"register_operational_tools(",b"def browser_request(",b"from audit_logger import audited")):
        raise ValueError("LEGACY_REGISTRATION_NOT_FOUND")
    ast.parse(original)
    candidate=original.replace(ANCHOR,INSERT+ANCHOR)
    ast.parse(candidate)
    if candidate.replace(INSERT,b"",1)!=original:
        raise ValueError("LEGACY_BYTES_CHANGED")
    return candidate
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.source.is_symlink() or a.output.exists() or a.output.is_symlink() or a.source.resolve()==a.output.resolve():
        p.error("Independent regular files required")
    old=a.source.read_bytes()
    new=patch(old)
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
    with os.fdopen(fd,"wb") as f:f.write(new)
    print("LEGACY_SERVER_BYTES_PRESERVED: PASS")
    print("BEFORE_SHA256:",hashlib.sha256(old).hexdigest())
    print("AFTER_SHA256:",hashlib.sha256(new).hexdigest())
if __name__=="__main__":main()
