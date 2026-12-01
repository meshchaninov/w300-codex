#!/usr/bin/env python3
"""Identify W300 RED49 and read GDFS twice through pinned RAM loaders.

No firmware/GDFS write or erase commands. On completion disconnect USB before
powering on. Backups contain device-specific data and are saved mode 0600.
"""
import argparse
import json
from pathlib import Path
from se_usb import wait_flash
from usb_cid import identify
from se_gdfs import BackupSession


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait', type=float, default=300)
    args = parser.parse_args()
    link = wait_flash(args.wait)
    try:
        identity = identify(link)
        report = BackupSession(link, identity).run()
        summary = {'status': report['status'], 'phone_cid': identity['phone_cid'],
                   'certificate_color': identity['certificate_color'], 'otp_cid': report['otp']['cid'],
                   'backup': report['backup'], 'termination': report['termination']}
        print(json.dumps(summary, indent=2))
    finally:
        link.close()


if __name__ == '__main__':
    main()
