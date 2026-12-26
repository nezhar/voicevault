import colors from 'tailwindcss/colors';

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      // Design tokens. Components use these names, not raw palette colours, so the brand
      // colour and the status colours can change in one place.
      colors: {
        primary: colors.blue,
        danger: colors.red,
        success: colors.green,
        warning: colors.amber,
      },
      // One radius per kind of surface: buttons and inputs, cards and panels, dialogs.
      borderRadius: {
        control: '0.5rem',
        card: '0.75rem',
        dialog: '1rem',
      },
      zIndex: {
        toast: '70',
      },
    },
  },
  plugins: [],
};
