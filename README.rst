archiver-get
============

About
-----

archiver-get is a command-line utility to download Process Variable (PV) data
and metadata from an EPICS Archiver Appliance in camonitor (default), aligned
table, semicolon-separated CSV, or raw JSON format. It also supports checking
whether PVs exist and finding PVs by regular expression.

Author
------

Goetz Pfeiffer <goetzpf@googlemail.com>

Homepage
--------

https://goetzpf.github.io/archiver-get/

Documentation
-------------

Documentation is in directory "doc" in the archiver-get Python directory. You can
read it by entering::

  "file://<archiver-get-dir>/doc/html/index.html" as URL in your browser.

The documentation is also available on the web at:

https://goetzpf.github.io/archiver-get/

The sources are written in ReStructuredText format. Sphinx / docutils
(http://docutils.sourceforge.net/) is used to generate html documentation from
this format. The ReStructuredText sources are distributed along with the html
documentation.

Installation
------------

From PyPI
+++++++++

In order to install archiver-get with `pip <https://en.wikipedia.org/wiki/Pip_(package_manager)>`_,
you use the command::

  pip install --user archiver-get

You find documentation for the usage of pip at `Installing Python Modules
<https://docs.python.org/3/installing/index.html#installing-index>`_.

Install from source (tar.gz or zip file)
++++++++++++++++++++++++++++++++++++++++

Download the file from here:

+ https://github.com/goetzpf/archiver-get/releases

Download archiver-get_[version].tar.gz from this web site.

The archiver-get distribution contains the file pyproject.toml. To
install archiver-get from source you always use `pip`.

The following chapters are just *examples* how you could install
archiver-get. For a complete list of all possibilities see
`<https://docs.python.org/3/installing/index.html#installing-index>`_.

For installing archiver-get this way, enter::

  pip install --user <TAR-FILE>

If you want to install the program in a separate directory for testing,
you may execute these commands::

  cd $HOME && python -m venv VENV
  source $HOME/VENV/bin/activate
  pip install <TAR-FILE>
