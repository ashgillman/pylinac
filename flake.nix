{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs =
    {
      nixpkgs,
      flake-utils,
      ...
    }:
    flake-utils.lib.eachSystem [
      "aarch64-darwin"
      "x86_64-linux"
      "aarch64-linux"
    ] (
      system:
      let
        pkgs = import nixpkgs {
          inherit system;
          config.allowUnsupportedSystem = true;
          overlays = [
            (
              final: prev: {
                python312 = prev.python312.override {
                  packageOverrides =
                    pyFinal: pyPrev: {
                      argue = pyPrev.buildPythonPackage rec {
                        pname = "argue";
                        version = "0.3.1";
                        format = "wheel";
                        src = prev.fetchPypi {
                          inherit pname version format;
                          dist = "py3";
                          python = "py3";
                          abi = "none";
                          platform = "any";
                          hash = "sha256-0nwwe2vK/OpyAkrkNtu3rw/N3RrfNLmpOvMmP/x/CJI=";
                        };
                        doCheck = false;
                      };
                      py-linq = pyPrev.buildPythonPackage rec {
                        pname = "py-linq";
                        version = "1.4.0";
                        format = "setuptools";
                        src = prev.fetchurl {
                          url = "https://files.pythonhosted.org/packages/source/p/py-linq/py_linq-1.4.0.tar.gz";
                          hash = "sha256-da8bYYuCBuWpUF0dn50bqpGBHbndL2bDvXX3KsnbFVE=";
                        };
                        propagatedBuildInputs = [
                          pyPrev.future
                          pyPrev.six
                        ];
                        doCheck = false;
                      };
                      quaac = pyPrev.buildPythonPackage rec {
                        pname = "quaac";
                        version = "1.0.2";
                        format = "wheel";
                        src = prev.fetchPypi {
                          inherit pname version format;
                          dist = "py3";
                          python = "py3";
                          abi = "none";
                          platform = "any";
                          hash = "sha256-bt331hbeZeczv3xtf+vz5Gaiw888lpz8n1CJKHB88dw=";
                        };
                        propagatedBuildInputs = [
                          pyPrev.annotated-types
                          pyPrev.email-validator
                          pyPrev.pydantic
                          pyPrev.pyyaml
                        ];
                        doCheck = false;
                      };
                      autodoc-pydantic = pyPrev.buildPythonPackage rec {
                        pname = "autodoc-pydantic";
                        version = "2.2.0";
                        format = "wheel";
                        src = prev.fetchurl {
                          url = "https://files.pythonhosted.org/packages/py3/a/autodoc-pydantic/autodoc_pydantic-2.2.0-py3-none-any.whl";
                          hash = "sha256-jGo2+/btJwDqnG0h6natVBtiH73xa1qA7gRnNUivTZU=";
                        };
                        propagatedBuildInputs = [
                          pyPrev.pydantic
                          pyPrev.pydantic-settings
                          pyPrev.sphinx
                        ];
                        doCheck = false;
                      };
                      imageio = pyPrev.imageio.overridePythonAttrs (_: {
                        doCheck = false;
                      });
                      imageio-ffmpeg = pyPrev.imageio-ffmpeg.overridePythonAttrs (_: {
                        doCheck = false;
                      });
                    };
                };
              }
            )
          ];
        };
        python = pkgs.python312;
        pythonEnv = python.withPackages (
          ps: with ps; [
            numpy
            scipy
            scikit-image
            tqdm
            pillow
            reportlab
            pydicom
            matplotlib
            tabulate
            pydantic
            quaac
            plotly
            typing-extensions
            argue
            py-linq
            google-cloud-storage
            nox
            parameterized
            pytest
            pytest-cov
            pytest-xdist
            sphinx
            sphinx-autobuild
            sphinx-copybutton
            sphinx-design
            furo
            autodoc-pydantic
          ]
        );
      in
      {
        devShells.default = pkgs.mkShell {
          packages = [
            pythonEnv
            pkgs.git
            pkgs.hatch
            pkgs.pre-commit
            pkgs.prek
            pkgs.ruff
            pkgs.basedpyright
          ];

          env = {
            PYTHONDONTWRITEBYTECODE = "1";
          };

          shellHook = ''
            export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
          '';
        };
      }
    );
}
