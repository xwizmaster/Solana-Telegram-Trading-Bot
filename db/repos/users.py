class UserRepoMixin:
    # ---------------------------
    # USERS
    # ---------------------------
    #region: User Table Methods
    async def insert_user(self, username, userid, firstname):
        """
        Insert a new user with the constraint that userid must be unique.
        ON CONFLICT will skip insertion if that user already exists.
        """
        query = """
            INSERT INTO users (username, userid, firstname)
            VALUES ($1, $2, $3)
            ON CONFLICT (userid) DO NOTHING
        """
        await self.execute_query(query, (username, userid, firstname), fetch=False)

    #endregion
