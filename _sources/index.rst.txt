.. image:: logo_hzb_big.png
   :align: right
   :target: http://www.helmholtz-berlin.de

=======================
Welcome to archiver-get
=======================

.. toctree::
   :maxdepth: 5
   :hidden:

   archiver-get
   license


A command-line tool to fetch data from the EPICS Archiver Appliance
===================================================================

.. This text is RST (ReStructured Text),
   see also http://docutils.sourceforge.net/rst.html

``archiver-get`` is a command-line utility to query and download Process
Variable (PV) archive data and metadata from an EPICS Archiver Appliance.

It supports multiple output formats including ``camonitor``-like output
(default), human-readable aligned tables (``--table``), semicolon-separated
CSV (``--csv``), and raw JSON (``--json``). In addition to fetching archive
data, it can check whether PVs exist in the archiver, retrieve PV metadata,
and search for PV names matching regular expressions.

:Author:
    Goetz Pfeiffer <goetzpf@googlemail.com>

:Version:
    |version|

.. seealso::
   `Goetz Pfeiffer's Project site <https://goetzpf.github.io/>`_
   for other open source projects.

License and copyright
=====================

Copyright (c) 2026 by `Helmholtz-Zentrum Berlin <https://www.helmholtz-berlin.de>`_.

This software of this project can be used under GPL v.3, see :doc:`license`.

Documentation
=============

You find comprehensive documentation here:

:doc:`archiver-get`

Distribution
============

Here is the directory with tar and wheel files:

`download archiver-get <https://sourceforge.net/projects/archiver-get/files>`_

Repository access
=================

You can either access the software repository by a web interface:

`browse archiver-get repository <https://sourceforge.net/p/archiver-get/code>`_.

Or, if you plan to extend or improve archiver-get I would recommend that you get
a clone of the repository with this command::

  hg clone http://hg.code.sf.net/p/archiver-get/code archiver-get-code

archiver-get at sourceforge
===========================

You find the sourceforge summary page for archiver-get at
`archiver-get at Sourceforge <https://sourceforge.net/projects/archiver-get/>`_.
