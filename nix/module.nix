{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.programs.belloc;
in {
  options.programs.belloc = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Ці ўключыць belloc — лаўнчар беларускіх перакладаў гульняў.";
    };
    package = lib.mkOption {
      type = lib.types.package;
      # З сістэмнага nixpkgs бяром тыя ж Qt і Python, што і астатнія праграмы.
      default = pkgs.callPackage ./package.nix {};
      defaultText = lib.literalMD "belloc з гэтага flake, сабраны з сістэмным nixpkgs";
      description = "Які пакет belloc усталяваць.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [cfg.package];
    warnings = lib.optional (!config.programs.steam.enable)
      "programs.belloc: опцыя programs.steam.enable выключана. Лаўнчар шукае гульні ў бібліятэках Steam. Папку гульні можна пазначыць уручную.";
  };
}
