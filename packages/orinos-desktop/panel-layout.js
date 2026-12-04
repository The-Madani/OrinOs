// New-account layout only. Reuse Plasma's maintained panel and input-method
// handling instead of replacing the shell or depending on third-party widgets.
loadTemplate("org.kde.plasma.desktop.defaultPanel");

var screens = desktopsForActivity(currentActivity());
for (var i = 0; i < screens.length; i++) {
    screens[i].wallpaperPlugin = "org.kde.image";
    screens[i].currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    screens[i].writeConfig("Image", "file:///usr/share/backgrounds/orinos.png");
}

var desktopPanels = panels();
for (var p = 0; p < desktopPanels.length; p++) {
    desktopPanels[p].location = "bottom";
    var applets = desktopPanels[p].widgets();
    for (var a = 0; a < applets.length; a++) {
        if (applets[a].type === "org.kde.plasma.icontasks") {
            applets[a].currentConfigGroup = ["General"];
            applets[a].writeConfig("launchers", ["applications:org.kde.dolphin.desktop", "applications:kitty.desktop", "applications:systemsettings.desktop"]);
        }
        if (applets[a].type === "org.kde.plasma.kickoff") {
            applets[a].currentConfigGroup = ["General"];
            applets[a].writeConfig("icon", "orinos-logo");
        }
    }
}
