---
name: git-commit-push
display_name: Git 提交并推送
display_name_en: Git Commit and Push
description: 通过 /git-commit-push 唤起。提交当前 Git 仓库改动，已配置远程时推送到远程；git remote 为空时只完成本地提交，不创建远程，也不把这件事当成失败。适用于提交代码、commit、push、推送。
description_zh: 提交当前仓库改动。有远程就推送，没有远程就只提交到本地。
description_en: Commit the current repository and push when a remote is configured. If no remote exists, commit locally only.
examples_zh:
  - "/git-commit-push"
  - "用这个技能把当前改动提交并推送到远程。"
  - "提交代码。这个仓库如果没有远程，就只提交到本地。"
examples_en:
  - "/git-commit-push"
  - "Commit the current changes and push them to the remote."
  - "Commit locally if this repository has no remote configured."
version: 1.0.0
disable-model-invocation: true
user-invocable: true
agent_created: true
---

# Git 提交并推送

本技能由 `/git-commit-push` 手动唤起。有远程就提交并 push；没有远程就只提交到本地。

## 安全

- 不要修改 git config。
- 不要使用 `--force`、`push --force`、`reset --hard`，也不要跳过钩子（`--no-verify`、`--no-gpg-sign`），除非用户当次明确要求。
- 不要提交密钥和凭证（`.env`、`credentials.json`、私钥等）。用户点名要提交时，先提醒再继续。
- 没有可提交的改动时，不要创建空提交。
- 不要新建远程仓库，不要执行 `git remote add`。
- push 被拒绝时保留本地提交，说明原因，不要改用强制推送。
- 不要使用需要交互的 git 参数（如 `git rebase -i`、`git add -i`）。

## 步骤

1. 在仓库根目录并行查看：

```bash
git status
git diff && git diff --staged
git log -8 --oneline
git remote -v
git status -sb
```

2. 阅读暂存和未暂存的改动，按近期提交说明的风格起草 1～2 句提交说明，写清为什么改，而不是只罗列文件。

3. `git add` 本次相关文件。不要加入密钥文件。

4. 用 HEREDOC 提交，以便说明可以换行：

```bash
git commit -m "$(cat <<'EOF'
提交说明写在这里。

EOF
)"
```

5. 提交被钩子拒绝时，先修好问题，再新建一次提交。不要 `--amend`，除非同时满足：用户明确要求 amend，或钩子自动改了文件且需要补进刚才这次由你创建的提交；该提交是你在本对话里创建的；并且还没有推送到远程。

6. 按远程情况处理：

   **`git remote` 为空**：停在本地提交。告诉用户没有配置远程，代码只在本地。

   **已有远程**：
   - 当前分支已有上游：`git push`
   - 没有上游，且存在 `origin`：`git push -u origin HEAD`
   - 没有上游，且只有一个非 `origin` 远程：`git push -u <该远程名> HEAD`
   - 没有上游且有多个远程、其中没有 `origin`：不要猜测，问用户推到哪一个。

   用户明确说只提交、不要推送时，跳过本步。

7. 再执行一次 `git status`，把提交哈希，以及是否已经推送（或只留在本地、或推送失败的原因）告诉用户。

## 结果怎么说

- 已推送：说明提交说明、短哈希、远程和分支。
- 无远程：说明提交已在本地完成，当前仓库没有配置远程。
- 推送失败：说明本地提交已保留，以及远程返回的原因。
