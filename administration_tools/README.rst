archiver-get administration scripts
===================================

How to create a new release
---------------------------

Cleanup before creating a new version
+++++++++++++++++++++++++++++++++++++

Run::

  ./cleanup.sh

Create a new version
++++++++++++++++++++

Show the current version with this command::

  ./show-version.sh

Make up a new version VERSION and create it with::

  ./new-version.sh <VERSION>

Rebuild documentation
+++++++++++++++++++++

Enter this command::

  ./doc-rebuild.sh

Create tar.gz distribution files
++++++++++++++++++++++++++++++++

Enter these commands::

  ./mk-dist.sh

Upload files to sourceforge
+++++++++++++++++++++++++++

Upload the documentation with::

  ./sourceforge-upload-html.sh

Upload the distribution files with::

  ./sourceforge-upload-distfiles.sh

Prepare the local repository
++++++++++++++++++++++++++++

Use these commands to change mq patches to regular mercurial patches::

  hg qcommit -m backup
  hg qfinish -a

Give a tag::

  hg tag <VERSION>

upload the repository to sourceforge
++++++++++++++++++++++++++++++++++++

Push all patches to the central sourceforge repository::

  ./sourceforge-push.sh

Upload to pypi
++++++++++++++

Note: ~/.pypirc must have this content (password omitted here)::

  [distutils]
  index-servers=
      pypi
      testpypi

  [testpypi]
  repository = https://test.pypi.org/legacy/
  username = __token__
  password = <PASSWORD-TOKEN FOR testpypi>

  [pypi]
  username = __token__
  password = <PASSWORD-TOKEN FOR pypi>

Since you cannot undo an upload of a specific version, first test with the
pypi test site.

pypi test site
::::::::::::::

Run::

  ./pypi-test-upload.sh

Now test with these commands::

  python3 -m venv tmp
  cd tmp
  bash
  source bin/activate
  pip install --index-url https://test.pypi.org/simple/ \
      --extra-index-url https://pypi.org/simple archiver-get
  archiver-get -h
  <ctrl-d>
  cd ..

If everything worked, remove the test directory with::

  rm -rf tmp

pypi site
:::::::::

Upload to pypi with::

  ./pypi-upload.sh

