"""Probe an installed Node runtime using private modules and a real test child."""

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    ProcessResult,
)

READY = "ZEEK_NODE_MODULES_READY"


def probe_arguments(executable: str) -> list[str]:
    # All generated files belong to the executor's disposable scratch. No project
    # script, package hook, or user input runs before operation admission.
    source = (
        "const fs=require('node:fs'),p=require('node:path'),cp=require('node:child_process');"
        "const dir=process.env.ZEEK_VALIDATION_SCRATCH;"
        "fs.writeFileSync(p.join(dir,'probe.cjs'),'module.exports=42;');"
        "fs.writeFileSync(p.join(dir,'probe.test.mjs'),"
        "\"import assert from 'node:assert/strict';import n from './probe.cjs';"
        'assert.equal(n,42);");'
        "const r=cp.spawnSync(process.execPath,['--test','probe.test.mjs'],"
        "{cwd:dir,encoding:'utf8'});"
        "if(r.status!==0){process.stderr.write(r.stdout||'');"
        "process.stderr.write(r.stderr||'');process.exit(1);}"
        f"console.log('{READY}');"
    )
    return [executable, "-e", source]


def validate_probe(result: ProcessResult) -> None:
    if result.exit_code == 0 and result.reason == "completed" and READY.encode() in result.stdout:
        return
    raise OSError(
        "Node cannot load private modules and test subprocesses inside this isolation policy. "
        "No project command was started. Repair the runtime instead of retrying project tests. "
        + (result.stderr or result.stdout).decode("utf-8", errors="replace")[:1000]
    )
