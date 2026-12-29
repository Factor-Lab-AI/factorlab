"""Exercise the generated user's code in isolation, including missing observations."""

from __future__ import annotations

import runpy
import subprocess
import sys
import tomllib

import pytest


def test_template_business_code_is_real(tmp_path):
    path = tmp_path / "research"
    cmd = subprocess.run([sys.executable,"-B","-m","factorlab","init",str(path)],capture_output=True)
    assert cmd.returncode == 0 and (path/"factorlab.toml").is_file(), "no project context"
    cfg = tomllib.loads((path/"factorlab.toml").read_text())
    def plugin(folder, entry):
        obj = runpy.run_path(str(path / folder / (entry["module"]+".py")))["build"]()
        assert (obj.name,obj.version) == (entry["id"],entry["version"])
        return obj
    source = plugin("production",cfg["source"])
    assert source.reports is None and len(source.sessions) == 60
    assert len(source.bars) == 60*len(source.membership) and len(source.membership) == 4
    fac = plugin("factors",cfg["factors"][0])
    dates = [s["bar_end"] for s in source.sessions]
    observations = [
        dict(sid="X",bar_end=at,available_at=at,close=value)
        for at,value in zip(dates,[100,90,99,109,110,121])
    ]
    def compute(rows):
        return fac.compute({"membership":[{"sid":"X","start":dates[0],"end_excl":None,
                                          "available_at":dates[0]}],"bars":rows},
                           [dates[0],dates[5]],fac.default_params)
    first,last = compute(observations)
    assert first["value"] is None
    assert last["value"] == pytest.approx(0.21)
    assert compute(observations[:2]+observations[3:])[-1]["value"] is None
    assert compute(observations+[dict(observations[0],available_at=dates[7],close=1)])[-1] == last
    model = plugin("models",cfg["models"][0])
    rows = [dict(sid="X",signal_at=dates[i],features={"x":x},label=x*2+1)
            for i,x in enumerate([-1,0,1])]
    state = model.fit(rows,("x",),model.default_params,{})
    assert state.weights[0] == pytest.approx(2)
    assert model.predict(state,[{"sid":"Y","signal_at":dates[7],"features":{"x":2}}])[0]["score"] == pytest.approx(5)
    with pytest.raises(ValueError):
        model.fit([],("x",),model.default_params,{})
    strategy = plugin("strategies",cfg["strategies"][0])
    assert strategy.decide([{"sid":"X","value":3},{"sid":"Y","value":2}],{"count":1}) == {"X":1.0}
    assert strategy.decide([],strategy.params) == {}
