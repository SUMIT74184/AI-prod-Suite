/**
 * Clerk component styling to match the app's dark theme (variable names are Clerk 7's).
 */
export const clerkAppearance = {
  variables: {
    colorPrimary: '#ff7a17',
    colorPrimaryForeground: '#0a0a0a',
    colorBackground: '#0f0f11',
    colorForeground: '#ffffff',
    colorMutedForeground: '#9ca3af',
    colorInput: '#141416',
    colorInputForeground: '#ffffff',
    colorBorder: 'rgba(255,255,255,0.1)',
    colorNeutral: '#ffffff',
    colorDanger: '#f87171',
    borderRadius: '0.75rem',
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif',
  },
}

/** For SignIn/SignUp placed inside AuthShell, which already draws the heading and footer. */
export const embeddedAuthAppearance = {
  ...clerkAppearance,
  elements: {
    rootBox: 'w-full',
    cardBox: 'w-full shadow-none border-0 bg-transparent',
    card: 'bg-transparent shadow-none p-0',
    header: 'hidden',
    footer: 'hidden',
  },
}
