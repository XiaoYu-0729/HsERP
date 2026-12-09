"""文件管理路由（挂在 ``/api/files/``）。"""
from django.urls import path

from apps.filestore import views

urlpatterns = [
    path("scope/", views.FileScopeView.as_view(), name="files-scope"),
    path("list/", views.FileListView.as_view(), name="files-list"),
    path("upload/", views.FileUploadView.as_view(), name="files-upload"),
    path("mkdir/", views.FileMkdirView.as_view(), name="files-mkdir"),
    path("rename/", views.FileRenameView.as_view(), name="files-rename"),
    path("move/", views.FileMoveView.as_view(), name="files-move"),
    path("delete/", views.FileDeleteView.as_view(), name="files-delete"),
    path("download/", views.FileDownloadView.as_view(), name="files-download"),
    path("preview/", views.FilePreviewView.as_view(), name="files-preview"),
    path("docx/", views.FileDocxView.as_view(), name="files-docx"),
    path("tree/", views.FileTreeView.as_view(), name="files-tree"),
    path("raw/", views.FileRawView.as_view(), name="files-raw"),
]
