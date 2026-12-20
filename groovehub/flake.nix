{
  description = "groovehub's relay: Node 22 and the Netlify CLI, for developing, testing and deploying it";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "aarch64-darwin" "x86_64-darwin" "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in {
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [ pkgs.nodejs_22 pkgs.netlify-cli ];
          shellHook = ''
            echo "groovehub relay: node $(node --version), $(netlify --version 2>/dev/null | head -1)"
          '';
        };
      });
    };
}
