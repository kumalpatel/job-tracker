import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Every reload of page data goes through refreshInPlace (DESIGN.md, Scroll and focus).
  {
    files: ["**/*.{ts,tsx}"],
    ignores: ["components/app/refresh-in-place.ts", "e2e/**", "tests/**"],
    rules: {
      // Any `.refresh` (router.refresh(), useRouter().refresh(), r.refresh, a destructured refresh)
      // and next/cache's refresh(): nothing in this app has another `refresh` method.
      "no-restricted-syntax": [
        "error",
        {
          selector: "MemberExpression[property.name='refresh']",
          message: "Use useRefreshInPlace() from components/app/refresh-in-place.ts: a bare router.refresh() can move the page (DESIGN.md, Scroll and focus).",
        },
        {
          selector: "VariableDeclarator[id.type='ObjectPattern'][init.callee.name='useRouter'] Property[key.name='refresh']",
          message: "Use useRefreshInPlace() from components/app/refresh-in-place.ts: a bare router.refresh() can move the page (DESIGN.md, Scroll and focus).",
        },
      ],
      "no-restricted-imports": [
        "error",
        { paths: [{ name: "next/cache", importNames: ["refresh"], message: "Reload from the page with useRefreshInPlace() (DESIGN.md, Scroll and focus)." }] },
      ],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    ".next-e2e/**",
    ".next-review/**",
    "test-results/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
