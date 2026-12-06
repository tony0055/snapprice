"""Build the existing single-source engine into a private package namespace."""
from pathlib import Path
import shutil
from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).parent
MODULES = ('agent_contract', 'agent_engine', 'jev_service', 'decision_service', 'mcp_server', 'candidate_sources')
REWRITES = {
    'agent_engine': ('agent_contract', 'jev_service'),
    'jev_service': ('decision_service',),
    'candidate_sources': ('agent_contract', 'decision_service'),
}

class BuildToolkit(build_py):
    def run(self):
        super().run()
        core = Path(self.build_lib) / 'snapprice' / '_core'
        core.mkdir(parents=True, exist_ok=True)
        (core / '__init__.py').write_text('"""Packaged copies of the canonical source modules."""\n')
        for module in MODULES:
            source = (ROOT / (module + '.py')).read_text()
            for dependency in REWRITES.get(module, ()):
                old = 'from ' + dependency + ' import '
                if source.count(old) != 1:
                    raise RuntimeError('Source import changed: ' + module)
                source = source.replace(old, 'from .' + dependency + ' import ')
            (core / (module + '.py')).write_text(source)
        shutil.copytree(ROOT / 'schemas', core / 'schemas', dirs_exist_ok=True)
        shutil.copytree(ROOT / 'skills' / 'snapprice', Path(self.build_lib) / 'snapprice' / 'skill', dirs_exist_ok=True)

setup(cmdclass={'build_py': BuildToolkit})
