import { clerkMiddleware, createRouteMatcher } from '@clerk/nextjs/server'

// Pages that need a signed-in user. The backend checks the token on every API
// call as well, so this is for redirecting to sign-in, not the only guard.
const isProtected = createRouteMatcher(['/modules(.*)', '/admin(.*)'])

export default clerkMiddleware(async (auth, req) => {
  if (isProtected(req)) await auth.protect()
})

export const config = {
  matcher: [
    // Skip Next.js internals and static files
    '/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest|mp4)).*)',
    // Always run for API routes
    '/(api|trpc)(.*)',
  ],
}
