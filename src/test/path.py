from pathlib import Path

print(Path("src/test/path.py").resolve())
print(Path("src/test/path.py").absolute())
print(Path("src/test/path.py"))
print(Path("src", "test", "path.py"))
print(Path.cwd());
print(Path.home());
print(Path.joinpath(Path.cwd(), "src", "test", "path.py")) # safe way to join paths in cross-platform manner

