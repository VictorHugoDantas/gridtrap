import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

// Dados capturados pelo honeypot (nome de AS, cidade, bytes do payload) chegam até a tela.
// Qualquer caminho que interprete string como HTML vira XSS armazenado.
const htmlSinks = [
  {
    selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
    message: "Renderize como texto; dados capturados são hostis.",
  },
  {
    selector: "MemberExpression[property.name=/^(innerHTML|outerHTML)$/]",
    message: "Use textContent.",
  },
  {
    selector: "CallExpression[callee.property.name=/^(setHTML|insertAdjacentHTML)$/]",
    message: "Use setDOMContent/textContent.",
  },
];

export default defineConfig([
  globalIgnores(["dist", "dist-demo", "coverage"]),
  js.configs.recommended,
  tseslint.configs.strictTypeChecked,
  reactHooks.configs.flat["recommended-latest"],
  {
    languageOptions: {
      globals: globals.browser,
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    rules: {
      "no-restricted-syntax": ["error", ...htmlSinks],
      "@typescript-eslint/restrict-template-expressions": ["error", { allowNumber: true }],
    },
  },
  {
    files: ["eslint.config.js"],
    extends: [tseslint.configs.disableTypeChecked],
  },
]);
