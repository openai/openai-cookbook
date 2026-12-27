import js from "@eslint/js"
import pluginNext from "@next/eslint-plugin-next"
import { defineConfig } from "eslint/config"
import eslintConfigPrettier from "eslint-config-prettier"
import pluginReactHooks from "eslint-plugin-react-hooks"
import globals from "globals"
import tseslint from "typescript-eslint"

export default defineConfig(
  {
    ignores: [".next/**", "coverage/**", "next-env.d.ts", "node_modules/**"],
  },
  js.configs.recommended,
  eslintConfigPrettier,
  tseslint.configs.recommended,
  {
    languageOptions: {
      globals: {
        ...globals.browser,
        ...globals.serviceworker,
      },
    },
  },
  pluginNext.configs["core-web-vitals"],
  pluginReactHooks.configs.flat.recommended
)
