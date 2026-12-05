# Contributor setup

The blog is a Jekyll site in `blog/`. Choose one of these Ruby installation paths.

## Installing with administrator access

1. Install Ruby, RubyGems (which provides `gem`), and Jekyll's build tools:

   ```bash
   sudo apt update
   sudo apt install ruby-full ruby-rubygems build-essential zlib1g-dev
   sudo gem install bundler jekyll
   ```

2. Confirm Ruby, Bundler, and Jekyll are available:

   ```bash
   ruby --version
   gem --version
   bundle --version
   jekyll --version
   ```

No gem `PATH` setup is needed for this system-wide install.

## Installing without administrator access

This path installs Ruby through Conda in your home directory. Conda must already be installed.

1. Create and activate an environment with Ruby:

   ```bash
   conda create --name fogg-blog -c conda-forge ruby -y
   conda activate fogg-blog
   ```

2. Install Bundler and Jekyll for your user:

   ```bash
   gem install --user-install bundler jekyll
   ```

3. Add the user gem executables to `PATH` in the current terminal. Repeat this after activating the environment in each new terminal:

   ```bash
   export PATH="$(ruby -e 'print Gem.user_dir')/bin:$PATH"
   ```

4. Confirm the tools are available:

   ```bash
   ruby --version
   gem --version
   bundle --version
   jekyll --version
   ```

To make the `PATH` change persistent, add that export command to `~/.bashrc`.

## Preview the blog

From the repository root, run the preview server:

```bash
jekyll serve --source blog --baseurl /fogg
```

Open <http://127.0.0.1:4000/fogg/>. Jekyll rebuilds the site when blog files change; stop the server with `Ctrl+C`.

GitHub Actions builds and deploys the same `blog/` directory when changes are pushed to `master`. The repository’s Pages build source must be set to **GitHub Actions** under **Settings → Pages**.
