"""Exercise brand package contents and first-login defaults without a desktop.

All writes go into TemporaryDirectory. GUI tools are stubbed, Fish and Kitty
parsers are used when already installed, and nothing is downloaded/installed.
"""
import configparser
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / 'packages/orinos-desktop'
BRANDING = ROOT / 'packages/orinos-branding'


class DesktopIdentity(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='orinos-identity-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def stage(self, source):
        package = self.root / source.name
        package.mkdir()
        command = ('set -eu; source "$1/PKGBUILD"; srcdir="$1"; pkgdir="$2"; '
                   'for asset in "${source[@]}"; do test -f "$srcdir/$asset"; done; package')
        subprocess.run(['bash', '-c', command, 'stage', str(source), str(package)],
                       check=True, capture_output=True, text=True)
        return package

    def test_package_installs_global_theme_terminals_login_and_shell(self):
        desktop, branding = self.stage(DESKTOP), self.stage(BRANDING)
        for relative in (
                'usr/share/plasma/look-and-feel/org.orinos.desktop/metadata.json',
                'usr/share/plasma/look-and-feel/org.orinos.desktop/contents/defaults',
                'usr/share/plasma/look-and-feel/org.orinos.desktop/contents/layouts/org.kde.plasma.desktop-layout.js',
                'etc/skel/.config/kitty/kitty.conf', 'etc/skel/.config/kdeglobals',
                'etc/skel/.config/kscreenlockerrc', 'usr/share/konsole/OrinOs.profile',
                'usr/share/sddm/themes/orinos/Main.qml',
                'etc/sddm.conf.d/20-orinos-theme.conf'):
            with self.subTest(path=relative):
                self.assertTrue((desktop / relative).is_file())
        self.assertTrue(os.access(branding / 'usr/bin/orinos-shell', os.X_OK))
        self.assertTrue((branding / 'usr/share/fish/vendor_functions.d/fish_prompt.fish').is_file())
        metadata = json.loads((desktop / 'usr/share/plasma/look-and-feel/org.orinos.desktop/metadata.json').read_text())
        self.assertEqual(metadata['KPlugin']['Id'], 'org.orinos.desktop')

    def test_kde_and_kitty_share_the_installer_palette(self):
        config = configparser.ConfigParser(interpolation=None)
        config.read(DESKTOP / 'OrinOsDark.colors')
        self.assertEqual(config['Colors:Window']['BackgroundNormal'], '17,22,28')
        self.assertEqual(config['Colors:Selection']['BackgroundNormal'], '0,180,170')
        kitty = (DESKTOP / 'kitty.conf').read_text()
        self.assertIn('background #11161c', kitty)
        self.assertIn('selection_background #00b4aa', kitty)
        self.assertIn('copy_on_select yes', kitty)
        self.assertIn('dynamic_background_opacity yes', kitty)
        self.assertIn('map ctrl+shift+q close_tab', kitty)
        config.read(DESKTOP / 'kdeglobals')
        self.assertEqual(config['General']['ColorScheme'], 'OrinOsDark')
        self.assertEqual(config['General']['TerminalApplication'], 'kitty')

    def test_pacman_uses_color_and_candy_progress(self):
        config = (ROOT / 'profiles/common/pacman.conf').read_text()
        options = config.split('[options]', 1)[1].split('\n[', 1)[0]
        self.assertRegex(options, r'(?m)^Color\s*$')
        self.assertRegex(options, r'(?m)^ILoveCandy\s*$')

    def apply_fixture(self):
        tools = self.root / 'bin'
        tools.mkdir()
        log = self.root / 'commands'
        for name in ('plasma-apply-lookandfeel', 'plasma-apply-colorscheme',
                     'plasma-apply-wallpaperimage', 'kwriteconfig6'):
            path = tools / name
            path.write_text('#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$TEST_COMMANDS"\n')
            path.chmod(0o755)
        data = self.root / 'share/color-schemes'
        data.mkdir(parents=True)
        (data / 'OrinOsDark.colors').write_text('synthetic scheme')
        wallpaper = self.root / 'wallpaper.png'
        wallpaper.write_text('synthetic wallpaper')
        environment = dict(os.environ, PATH=f'{tools}:{os.environ["PATH"]}',
                           HOME=str(self.root / 'home'),
                           XDG_STATE_HOME=str(self.root / 'state'),
                           TEST_COMMANDS=str(log), ORINOS_DATA_DIR=str(data.parent),
                           ORINOS_WALLPAPER=str(wallpaper))
        return environment, log

    def test_defaults_apply_once_and_do_not_overwrite_later_preferences(self):
        environment, log = self.apply_fixture()
        command = ['bash', str(DESKTOP / 'orinos-apply-desktop.sh')]
        subprocess.run(command, env=environment, check=True, capture_output=True)
        first = log.read_text()
        self.assertIn('org.orinos.desktop', first)
        self.assertIn('TerminalApplication kitty', first)
        self.assertTrue((self.root / 'state/orinos/desktop-v1').is_file())
        subprocess.run(command, env=environment, check=True, capture_output=True)
        self.assertEqual(log.read_text(), first)
        subprocess.run(command + ['--reset'], env=environment, check=True, capture_output=True)
        self.assertEqual(log.read_text(), first + first)

    def test_failed_application_does_not_mark_defaults_complete(self):
        environment, _ = self.apply_fixture()
        (self.root / 'bin/plasma-apply-colorscheme').write_text('#!/bin/sh\nexit 1\n')
        result = subprocess.run(['bash', str(DESKTOP / 'orinos-apply-desktop.sh')],
                                env=environment, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'state/orinos/desktop-v1').exists())

    def test_fish_prompt_parses_and_retains_failure_status(self):
        fish = shutil.which('fish')
        if not fish:
            self.skipTest('Fish is not installed; do not download it for tests')
        prompt = BRANDING / 'fish_prompt.fish'
        subprocess.run([fish, '--no-config', '--no-execute', str(prompt)], check=True)
        result = subprocess.run([fish, '--no-config', '-c',
                                 'source "$argv[1]"; false; fish_prompt', str(prompt)],
                                env=dict(os.environ, HOME=str(self.root)),
                                capture_output=True, text=True, check=True)
        self.assertIn('OrinOs', result.stdout)
        self.assertIn('[1]', result.stdout)

    def test_kitty_configuration_uses_the_real_parser(self):
        kitty = shutil.which('kitty')
        if not kitty:
            self.skipTest('Kitty is not installed; do not download it for tests')
        script = ('from kitty.config import load_config; errors=[]; '
                  f'load_config({str(DESKTOP / "kitty.conf")!r}, accumulate_bad_lines=errors); '
                  'assert not errors, errors')
        subprocess.run([kitty, '+runpy', script], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
