archiver-get administration scripts
===================================

How to create a new release
---------------------------

1. Cleanup before creating a new version::

     ./cleanup.sh

2. Check and bump the version::

     ./show-version.sh
     ./new-version.sh <VERSION>

3. Rebuild documentation::

     ./doc-rebuild.sh

4. Create tar.gz and wheel distribution files::

     ./mk-dist.sh

5. Upload documentation and distribution files to SourceForge::

     ./sourceforge-upload-html.sh
     ./sourceforge-upload-distfiles.sh

6. Finish mq patches (if any), tag, and push to SourceForge::

     hg qcommit -m backup
     hg qfinish -a
     hg tag <VERSION>
     ./sourceforge-push.sh

7. Test on TestPyPI and upload to PyPI::

     ./pypi-test-upload.sh
     ./pypi-upload.sh
