{
  description = "belloc — лаўнчар беларускіх перакладаў гульняў для NixOS";

  inputs.nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";

  outputs = {nixpkgs, ...}: {
    packages.x86_64-linux.default = nixpkgs.legacyPackages.x86_64-linux.callPackage ./nix/package.nix {};
    nixosModules.default = ./nix/module.nix;
  };
}
