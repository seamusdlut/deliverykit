"""Print the root of this installed DeliveryKit entry."""
from pathlib import Path

root = Path(__file__).resolve(strict=True).parents[2]
for name in ('upstream.lock', 'tools/upstream.py', 'tools/paths.py'):
    if not (root / name).is_file():
        raise SystemExit(f'DeliveryKit 缺少 {root / name}')
print(root)
