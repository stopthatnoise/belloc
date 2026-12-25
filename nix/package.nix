{
  lib,
  python3,
  writeShellScriptBin,
  makeDesktopItem,
  runCommand,
  imagemagick,
  symlinkJoin,
}: let
  py = python3.withPackages (ps:
    with ps; [
      (buildPythonPackage {
        pname = "belloc";
        version = "0.1.0";
        pyproject = true;
        src = lib.fileset.toSource {
          root = ../.;
          fileset = lib.fileset.unions [../pyproject.toml ../LICENSE ../core];
        };
        build-system = [setuptools];
        dependencies = [pycryptodome];
      })
      pyside6
      # Без гэтых бібліятэк модуль glacier не загрузіцца нават падчас самаправеркі.
      numpy
      lz4
    ]);
  app = "${../launcher}/app.py";
  # Без назвы файла ярлыка Qt задае ў Wayland app_id «python3». Тады акно
  # не звязваецца з belloc.desktop і губляе свой значок і назву на панэлі.
  bin = writeShellScriptBin "belloc" ''
    exec ${py}/bin/python -c '
    import runpy, sys
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.setDesktopFileName("belloc")
    sys.argv[0] = "${app}"
    sys.path.insert(0, "${../launcher}")
    runpy.run_path("${app}", run_name="__main__")
    ' "$@"
  '';
  icon = runCommand "belloc-icon" {nativeBuildInputs = [imagemagick];} ''
    mkdir -p $out/share/icons/hicolor/256x256/apps
    magick '${../launcher/icon.ico}[8]' $out/share/icons/hicolor/256x256/apps/belloc.png
  '';
  desktop = makeDesktopItem {
    name = "belloc";
    desktopName = "belloc";
    comment = "Беларускія пераклады гульняў";
    exec = "belloc";
    icon = "belloc";
    categories = ["Game"];
  };
in
  symlinkJoin {
    name = "belloc";
    paths = [bin icon desktop];
  }
