"""Only ship the numerical templates actually imported by the installed agent."""

from setuptools.command.build_py import build_py

TEMPLATES = {
    "mm_agent._ml": "time_series_forecast_template",
    "mm_agent._optimization": "network_flow_template",
    "mm_agent._evaluation": "topsis_template",
}


class BuildPy(build_py):
    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        if package not in TEMPLATES:
            return modules
        return [m for m in modules if m[1] in ("__init__", TEMPLATES[package])]
