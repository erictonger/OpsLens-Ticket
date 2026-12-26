"""传统 setuptools 打包配置（兼容 Python 3.9 与旧版 pip）。"""
from setuptools import find_packages, setup

setup(
    name="opslens-ticket",
    version="0.1.0",
    description="工单导出数据的质量审计与 SLA 重算工具：数据契约校验、营业窗口口径、重复单聚类、跨月趋势与双受众报告",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    author="OpsLens Contributors",
    license="MIT",
    url="https://github.com/erictonger/OpsLens-Ticket",
    project_urls={
        "Documentation": "https://github.com/erictonger/OpsLens-Ticket#readme",
        "Repository": "https://github.com/erictonger/OpsLens-Ticket.git",
        "Issues": "https://github.com/erictonger/OpsLens-Ticket/issues",
    },
    keywords=["csm", "customer-success", "sla", "ticket", "data-quality",
              "audit", "reporting", "opslens"],
    classifiers=[
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.9",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Topic :: Office/Business",
    ],
    package_dir={"": "src"},
    packages=find_packages(where="src"),
    package_data={"opslens_ticket": ["data/*.yaml"]},
    python_requires=">=3.9",
    install_requires=["PyYAML>=6.0"],
    extras_require={"dev": ["pytest>=7.0"]},
    entry_points={
        "console_scripts": [
            "opslens-ticket=opslens_ticket.cli:main",
        ],
    },
)
