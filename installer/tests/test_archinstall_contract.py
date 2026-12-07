"""Optional checks against real archinstall models and base-install code.

Run separately with archinstall and its Python dependencies importable. Only
the device scanner and operations on the host/target system are replaced;
models, size arithmetic, locale writing and base-install ordering are real.
No disk, mount, package installation or root privileges are used.
"""
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

# Importing archinstall's real device-handler singleton scans (and can mount)
# host filesystems. Replace it before importing any library installation code.
device_module = ModuleType('archinstall.lib.disk.device_handler')
device_module.device_handler = MagicMock()
sys.modules[device_module.__name__] = device_module

import archinstall.lib.installer as library  # noqa: E402
from archinstall.lib.log import logger  # noqa: E402
from archinstall.lib.models.device import SectorSize  # noqa: E402

spec = importlib.util.spec_from_file_location(
    'orinos_contract_backend', Path(__file__).resolve().parents[1] / 'install.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
backend.load_installation_library()


class ArchinstallContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='orinos-contract-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        old_log = logger.directory
        logger.path = self.root
        self.addCleanup(setattr, logger, 'path', old_log)
        mappings = patch.object(backend, 'check_encryption_mappings')
        mappings.start()
        self.addCleanup(mappings.stop)

    def layout(self, sector, *, wipe=True, existing=None):
        size = SectorSize(sector, backend.Unit.B)
        device = SimpleNamespace(device_info=SimpleNamespace(
            path=Path('/dev/synthetic'), sector_size=size,
            total_size=backend.Size(32768, backend.Unit.MiB, size)),
            partition_infos=existing or [])
        device_module.device_handler.get_device.return_value = device
        plan = {'disk': '/dev/synthetic', 'wipe': wipe, 'partitions': [
            {'kind': 'create', 'start_mib': 1, 'size_mib': 512,
             'fs': 'fat32', 'mountpoint': '/boot'},
            {'kind': 'create', 'start_mib': 513, 'size_mib': 0,
             'fs': 'ext4', 'mountpoint': '/'}],
            'encryption': {'password': 'synthetic-test-password'}}
        return plan, size

    def test_erase_and_encryption_with_real_size_and_partition_models(self):
        for sector in (512, 4096):
            with self.subTest(sector=sector):
                plan, _ = self.layout(sector)
                config = backend.build_disk_layout(plan)
                boot, root = config.device_modifications[0].partitions
                self.assertEqual(config.disk_encryption.partitions, [root])
                self.assertEqual(root.mountpoint, Path('/'))
                self.assertIn(backend.PartitionFlag.ESP, boot.flags)
                self.assertEqual(boot.start + boot.length, root.start)

    def test_dual_boot_overlap_is_rejected_by_real_size_arithmetic(self):
        plan, size = self.layout(512, wipe=False)
        device_module.device_handler.get_device.return_value.partition_infos = [
            SimpleNamespace(path=Path('/dev/synthetic1'),
                            start=backend.Size(100, backend.Unit.MiB, size),
                            length=backend.Size(400, backend.Unit.MiB, size))]
        with self.assertRaisesRegex(ValueError, 'overlap'):
            backend.build_disk_layout(plan)

    def test_tiny_root_or_oversized_swap_is_rejected_before_formatting(self):
        for swap_size in (0, 32768):
            with self.subTest(swap_size=swap_size):
                plan, _ = self.layout(512)
                if not swap_size:
                    plan['partitions'][1]['size_mib'] = 4096
                plan.update(swap='swapfile', swap_size_mib=swap_size)
                with self.assertRaisesRegex(ValueError, 'Root partition needs'):
                    backend.build_disk_layout(plan)

    def test_real_base_install_sets_keymap_before_packages_and_initramfs(self):
        for desktop in ('de', 'gb', 'ir'):
            with self.subTest(desktop=desktop):
                installation = library.Installer.__new__(library.Installer)
                installation.target = self.root
                installation._disk_config = SimpleNamespace(
                    lvm_config=None, device_modifications=[])
                installation._base_packages = ['base', 'mkinitcpio', 'cryptsetup']
                installation._helper_flags = {}
                installation._disable_fstrim = True
                installation.post_base_install = []
                installation._post_base_install_services = []
                installation._get_microcode = lambda: None
                installation.set_hostname = MagicMock()
                installation.set_locale = MagicMock()
                installation.set_keyboard_language = MagicMock()
                installation.enable_service = MagicMock()

                def verify_keymap(*args, **kwargs):
                    text = (self.root / 'etc/vconsole.conf').read_text()
                    self.assertIn(f'KEYMAP={backend.CONSOLE_KEYMAPS[desktop]}\n', text)
                    return True

                installation.pacman = MagicMock()
                installation.pacman.strap.side_effect = verify_keymap
                installation.mkinitcpio = MagicMock(side_effect=verify_keymap)
                config = backend.LocaleConfiguration(
                    kb_layout=backend.CONSOLE_KEYMAPS[desktop],
                    sys_lang='en_US.UTF-8', sys_enc='UTF-8')
                with patch.object(library, 'PacmanConfig'), patch.object(library, 'plugins', {}):
                    backend.run_minimal_installation(
                        installation,
                        hostname='orinos-test', locale_config=config)
                installation.set_keyboard_language.assert_not_called()
                installation.mkinitcpio.assert_called_once_with(['-P'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
