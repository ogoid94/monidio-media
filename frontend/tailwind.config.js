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
    extend: {
      // Sizes are in app.css, because phones get larger ones
      fontSize: {
        xs: ['var(--text-xs)', 'var(--text-xs-line)'],
        sm: ['var(--text-sm)', 'var(--text-sm-line)'],
        base: ['var(--text-base)', 'var(--text-base-line)'],
        lg: ['var(--text-lg)', 'var(--text-lg-line)']
      },
      colors: {
        // The app's red. White text needs 500 or darker.
        accent: {
          50: '#fff1f2',
          100: '#ffe0e3',
          200: '#ffb3bc',
          300: '#ff7d8c',
          400: '#f2415a',
          500: '#d62a43',
          600: '#c9233c',
          700: '#a81a31',
          800: '#8a172b',
          900: '#62121f',
          950: '#3d0a14'
        },
        // Tailwind's blue-grey, made warm to go with the red
        slate: {
          50: '#fdfbfa',
          100: '#f5efee',
          200: '#e9e2e2',
          300: '#d3caca',
          400: '#b3abab',
          500: '#8f8586',
          600: '#665a5b',
          700: '#4f4445',
          800: '#2f2526',
          900: '#1b1314',
          950: '#120e0f'
        }
      }
    }
  },
  plugins: []
};
