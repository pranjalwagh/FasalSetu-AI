/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          900: "#0B1528",
          800: "#12213D",
          700: "#1B3159",
        },
      },
    },
  },
  plugins: [],
};
