// CivicView. Copyright (c) 2026 Jeffrey De La Nuez. All rights reserved.
// Proprietary and confidential. See LICENSE at the repository root.

// Server layout that exists only to give this client-rendered route its
// own title, description and link preview. See lib/seo.js.
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata({
  title: 'Running for office?',
  description: 'Ask for a free CivicView page. Every candidate gets the same page and the same tools, for any party or no party.',
  path: '/running',
});

export default function Layout({ children }) {
  return children;
}
