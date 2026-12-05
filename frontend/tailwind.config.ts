import type { Config } from "tailwindcss"

export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      boxShadow: {
        '2xl': '0 25px 50px -12px rgb(0 0 0 / 0.15)',
        'glow-primary': '0 8px 30px rgba(234, 88, 12, 0.35)',
      },
    },
  },
  plugins: [
    require("@tailwindcss/typography"),
  ],
} satisfies Config