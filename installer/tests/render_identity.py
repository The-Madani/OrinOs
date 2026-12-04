#!/usr/bin/env python3
"""Render real Qt pages offscreen. Synthetic disk data; no backend or network."""
import argparse
import importlib.util
import os
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
SOURCE = Path(__file__).resolve().parents[1] / 'gui/orinos_installer.py'
spec = importlib.util.spec_from_file_location('orinos_preview', SOURCE)
gui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gui)
gui.network_online = lambda: False
gui.read_disks = lambda: [('/dev/test-preview', 'Synthetic test disk', 65536)]


def partitions(device):
    slot = f'{device} free [2]'
    gui.free_starts.clear()
    gui.free_starts[slot] = 30513
    return [gui.PartitionRow('/dev/test-preview1', 512, 'vfat', '', 'EFI', 1),
            gui.PartitionRow('/dev/test-preview2', 30000, 'ntfs', '', 'Other OS', 513),
            gui.PartitionRow(slot, 35022, 'freespace', '', '', 30513)]


gui.read_partitions = partitions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = gui.QApplication([])
    for language in ('en', 'fa'):
        wizard = gui.Wizard()
        wizard.pick_language(language)
        wizard._network_timer.stop()
        wizard.resize(1000, 700)
        wizard.show()
        for mode in ('auto', 'manual'):
            wizard.rb_auto.setChecked(mode == 'auto')
            wizard.rb_manual.setChecked(mode == 'manual')
            wizard.show_disk_page()
            app.processEvents()
            path = args.output / f'installer-{language}-{mode}.png'
            if not wizard.grab().save(str(path)):
                raise RuntimeError(f'Cannot save {path}')
        wizard.close()
    print(f'Rendered four native Qt previews in {args.output}; synthetic disks, no install or download.')


if __name__ == '__main__':
    main()
