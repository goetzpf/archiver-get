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

Upload files to github
++++++++++++++++++++++

Run::

  ./github-upload-html.sh

and follwow the instructions printed on the console.

Now go to "Releases" on the web site, click on "draft a new release". Select
a tag and upload the wheel and distribution tar file from directory ../dist.

Note: Currently this seems only to work with Chrome, not with Firefox.

Prepare the local repository
++++++++++++++++++++++++++++

Give a tag::

  git tag <VERSION>

upload the repository to github
+++++++++++++++++++++++++++++++

Push all patches to the central github repository::

  ./github-push.sh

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

