// SZ-15. Errors fail CI; everything else is a warning, held under a cap
// (`--max-warnings` in package.json's lint script) that only goes down:
// fix some, lower the number in the same PR.
import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y-x";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "coverage"] },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { "react-hooks": reactHooks, "jsx-a11y-x": jsxA11y },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // Accessibility, for screen-reader and keyboard-only visitors: the
      // jsx-a11y recommended set, every rule an error. Where the code is
      // right and the rule can't see it, the disable line says why.
      ...jsxA11y.configs.recommended.rules,
      // FilterSelect renders a <button>, so a <label> around it names it;
      // depth 3 reaches <label><input /><span><strong>text</strong></span>.
      "jsx-a11y-x/label-has-associated-control": ["error", { controlComponents: ["FilterSelect"], depth: 3 }],
      // The ones the codebase breaks today, as warnings until worked down.
      "@typescript-eslint/no-explicit-any": "warn",
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      "react-hooks/exhaustive-deps": "warn",
      // react-hooks 7's React Compiler rules: advice about how effects and
      // renders are written, not bugs today.
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/purity": "warn",
      "react-hooks/immutability": "warn",
      "react-hooks/refs": "warn",
    },
  },
);
