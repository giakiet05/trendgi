// Astro configuration of the documentation site (ADR-0054): static Starlight build, Vietnamese first, English second.
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { buildSidebar } from './src/sidebar.mjs';

export default defineConfig({
  site: process.env.DOCS_SITE_URL || 'https://docs.trendgi.io.vn',
  output: 'static',
  trailingSlash: 'ignore',
  // Vietnamese is the default locale but not the root, so the bare domain sends readers to it.
  redirects: { '/': '/vi/' },
  integrations: [
    starlight({
      title: { vi: 'Tài liệu TrendGi', en: 'TrendGi Docs' },
      logo: { src: './src/assets/logo.svg', alt: 'TrendGi' },
      favicon: '/favicon.svg',
      description: 'Hướng dẫn sử dụng, quản trị và giải thích cách TrendGi phát hiện trend.',
      defaultLocale: 'vi',
      locales: {
        vi: { label: 'Tiếng Việt', lang: 'vi' },
        en: { label: 'English', lang: 'en' },
      },
      social: [{ icon: 'github', label: 'GitHub', href: 'https://github.com/giakiet05/trendgi' }],
      editLink: { baseUrl: 'https://github.com/giakiet05/trendgi/edit/dev/apps/docs/' },
      lastUpdated: true,
      customCss: ['./src/styles/theme.css'],
      head: [
        { tag: 'link', attrs: { rel: 'preconnect', href: 'https://fonts.gstatic.com', crossorigin: true } },
        { tag: 'link', attrs: { rel: 'stylesheet', href: 'https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap' } },
      ],
      sidebar: buildSidebar(),
      // Icon-only theme and language switches, and resizable side columns (see each component's header).
      components: {
        Head: './src/components/Head.astro',
        ThemeSelect: './src/components/ThemeToggle.astro',
        LanguageSelect: './src/components/LanguageToggle.astro',
      },
    }),
  ],
});
