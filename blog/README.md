# FOGG Field Notes

A Markdown-first development journal published with GitHub Pages.

## Write a post

Create a file in `blog/_posts/` named `YYYY-MM-DD-short-title.md`. Start it with:

```yaml
---
layout: post
title: A clear title
date: 2026-12-05 09:00:00 +0800
excerpt: A one sentence preview for the notebook index.
---
```

Write the body in Markdown below the closing `---`. The post layout, index, and theme live in `_layouts/`, `index.html`, and `assets/style.css`.

## Publish

The workflow in `.github/workflows/blog-pages.yml` builds this directory and deploys it to GitHub Pages on pushes to `master` that touch `blog/` or the workflow. In the repository settings, open **Pages** and choose **GitHub Actions** as the build and deployment source. The site will be at <https://cheongqinxue.github.io/fogg/>.

For a local preview, install Ruby and Bundler, then run `jekyll serve --source blog --baseurl /fogg` from the repository root.
