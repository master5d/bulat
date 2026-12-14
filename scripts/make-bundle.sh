#!/bin/sh
# Пакет поставки (план 7, D8): dist/bulat-<sha>.tar.gz из git archive HEAD. Грязное дерево — отказ, код 2.
# Архив без .git, поэтому коммит едет файлом bulat/VERSION (план 42, задача 3; git >= 2.42).
set -eu
cd "$(git rev-parse --show-toplevel)"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "bundle: dirty_tree" >&2
    exit 2
fi
SHA=$(git rev-parse --short HEAD)
mkdir -p dist
git archive --format=tar.gz --prefix=bulat/ --add-virtual-file="bulat/VERSION:$SHA" -o "dist/bulat-$SHA.tar.gz" HEAD
echo "bundle=dist/bulat-$SHA.tar.gz"
