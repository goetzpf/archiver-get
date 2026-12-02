# Configuration file for the Sphinx documentation builder.

project = 'archiver-get'
copyright = '2026, Helmholtz-Zentrum Berlin GmbH'
author = 'Goetz Pfeiffer <goetzpf@googlemail.com>'
# The short X.Y version.
version = '1.0.0' #VERSION#
# The full version, including alpha/beta/rc tags.
release = version

extensions = ['sphinx.ext.autodoc', 'sphinx.ext.doctest', 'sphinx.ext.viewcode',
              'sphinx_rtd_theme'
             ]

templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

html_theme = 'sphinx_rtd_theme'

html_theme_options = {
    'collapse_navigation': False,
    'sticky_navigation': True,
    'navigation_depth': -1,
    'includehidden': True,
    'titles_only': False
}
