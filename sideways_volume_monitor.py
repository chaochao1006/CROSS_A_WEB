"""横盘爆量：same rules as 底部爆量, with only the relative-low filter disabled."""
import argparse

from bottom_volume_monitor import run


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--as-of')
    parser.add_argument('--output')
    parser.add_argument('--workers', type=int, default=8)
    args = parser.parse_args()
    run(args.as_of, args.output, args.workers, require_low=False)
