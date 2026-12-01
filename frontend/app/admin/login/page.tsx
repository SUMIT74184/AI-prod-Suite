import { redirect } from 'next/navigation'

// Admins sign in like everyone else; the dashboard checks admin access with the backend.
export default function AdminLoginPage() {
  redirect('/admin/dashboard')
}
