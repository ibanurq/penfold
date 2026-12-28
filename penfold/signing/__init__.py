"""Signing layer: digital signatures made with a certificate, and put in a PDF.

The key of the certificate is only in a process apart (worker.py), which signs with GnuTLS (gnutls.py, pkcs12.py and
cms.py); the rest of Penfold talks to it through signer.py.
"""
