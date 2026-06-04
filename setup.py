from setuptools import setup, find_packages

setup(
    name="tm_backend",
    version="0.1.0",
    packages=find_packages(),
    install_requires=[
        # Dependencies will be read from requirements.txt
        line.strip()
        for line in open("requirements.txt").readlines()
        if line.strip() and not line.startswith("#")
    ],
    python_requires=">=3.6",
) 