/** @type {import('tailwindcss').Config} */
export default {
  content: ['./src/**/*.{html,js,svelte,ts}'],
  darkMode: 'class',
  // No hover styles that stay on after a tap
  future: { hoverOnlyWhenSupported: true },
  theme: {
    screens: {
      sm: '640px',
      // Side menu layout. Phones held sideways and small tablets keep the phone layout.
      md: '1024px',
      lg: '1024px',
      xl: '1280px',
      '2xl': '1536px'
    },
    extend: {}
  },
  plugins: []
};
